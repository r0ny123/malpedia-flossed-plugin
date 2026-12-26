"""Runs the script in a real Ghidra, if GHIDRA_INSTALL_DIR names one. Needs a display."""

import json
import os
import runpy
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

if "GHIDRA_INSTALL_DIR" not in os.environ:
    pytest.skip("needs GHIDRA_INSTALL_DIR", allow_module_level=True)
if sys.platform == "linux" and "DISPLAY" not in os.environ:
    pytest.skip("needs a display", allow_module_level=True)
pyghidra = pytest.importorskip("pyghidra")

BASE = 0x1000


@pytest.fixture(scope="module")
def tool():
    launcher = pyghidra.launcher.HeadlessPyGhidraLauncher()
    launcher.vm_args = [option for option in launcher.vm_args if "headless" not in option]
    launcher.start()
    from ghidra.framework.plugintool import GenericStandAloneApplication, StandAlonePluginTool
    from jpype import JProxy

    application = JProxy(GenericStandAloneApplication, dict={"getToolServices": lambda: None})
    return StandAlonePluginTool(application, "test", False)


@pytest.fixture
def program(tool, request):
    from ghidra.program.database import ProgramDB
    from ghidra.program.model.data import TerminatedStringDataType, TerminatedUnicodeDataType
    from ghidra.program.model.lang import LanguageID
    from ghidra.program.util import DefaultLanguageService
    from ghidra.util.task import TaskMonitor
    from java.lang import Object

    language = DefaultLanguageService.getLanguageService().getLanguage(
        LanguageID(getattr(request, "param", "x86:LE:64:default"))
    )
    owner = Object()
    program = ProgramDB("test", language, language.getDefaultCompilerSpec(), owner)
    transaction = program.startTransaction("strings")
    base = program.getAddressFactory().getDefaultAddressSpace().getAddress(BASE)
    memory = program.getMemory()
    memory.createInitializedBlock("data", base, 0x10000, 0, TaskMonitor.DUMMY, False)
    for offset, encoding, kind in (
        (0, "ascii", TerminatedStringDataType),
        (0x10, "utf-16-le", TerminatedUnicodeDataType),
        (0x20, "ascii", TerminatedStringDataType),
    ):
        memory.setBytes(base.add(offset), "FIXME\0".encode(encoding))
        program.getListing().createData(base.add(offset), kind.dataType)
    program.endTransaction(transaction, True)
    yield program
    program.release(owner)


@pytest.fixture
def dialog(tool, program):
    from ghidra.app.nav import Navigatable
    from ghidra.app.tablechooser import TableChooserDialog
    from jpype import JProxy

    methods = {"hashCode": lambda: 1, "removeNavigatableListener": lambda listener: None}
    listing = JProxy(Navigatable, dict=methods)
    dialog = TableChooserDialog(tool, None, program, "test", listing, False)
    yield dialog
    dialog.close()


def places(program, count=1):
    block = program.getMemory().getBlock(program.getMinAddress())
    return [(block, offset) for offset in range(count)]


def cells(dialog, count):
    end = time.monotonic() + 30
    while dialog.isBusy() or dialog.getRowCount() < count:
        assert time.monotonic() < end
        time.sleep(0.05)
    table = dialog.getTable()
    columns = range(table.getColumnCount())
    names = [str(table.getColumnName(column)) for column in columns]
    return [
        dict(zip(names, (str(table.getValueAt(row, column)) for column in columns), strict=True))
        for row in range(dialog.getRowCount())
    ]


def script_of(tool, program, dialog, is_cancelled=lambda: False):
    printed, ended = [], []
    return SimpleNamespace(
        getCurrentProgram=lambda: program,
        getState=lambda: SimpleNamespace(getTool=lambda: tool),
        getMonitor=lambda: SimpleNamespace(setMessage=printed.append, isCancelled=is_cancelled),
        end=ended.append,
        println=printed.append,
        popup=printed.append,
        createTableChooserDialog=lambda title, executor: dialog,
        printed=printed,
        ended=ended,
    )


def test_script(tool, program, dialog, service):
    from malpedia_flossed_plugin.ghidra.config import CATEGORY
    from malpedia_flossed_plugin.ghidra.run import run

    script = script_of(tool, program, dialog)
    options = tool.getOptions(CATEGORY)
    options.setString("Service URL", service.url)
    options.setBoolean("Show duplicates", True)
    match = {"string": "FIXME", "matched": True, "families": ["a\u202e", "win.zeus"]}
    service.failures = [(200, {}, json.dumps({"data": [match]}).encode())]
    run(script)
    assert script.ended == [True]
    assert "a\\u202e (3 strings)" in script.printed[-1]
    assert script.printed[-1].startswith("3 shown, 3 known, 3 strings in total\n")
    rows = cells(dialog, 3)
    assert [row["String"] for row in rows] == ["FIXME"] * 3
    assert {row["Location"] for row in rows} == {"00001000", "00001010", "00001020"}
    assert "win.zeus" in rows[0]["Family names"]
    assert service.requests == ['"FIXME"']


def test_cancel(tool, program, stuck):
    from malpedia_flossed_plugin.ghidra.config import CATEGORY
    from malpedia_flossed_plugin.ghidra.run import run

    address = f"http://127.0.0.1:{stuck.getsockname()[1]}/"
    tool.getOptions(CATEGORY).setString("Service URL", address)
    end = time.monotonic() + 1
    script = script_of(tool, program, None, lambda: time.monotonic() > end)
    run(script)
    assert time.monotonic() < end + 3
    assert script.printed == [f"Looking up strings at {address}"]


def test_a_cancel_while_ranking_shows_nothing(tool, program, service, monkeypatch):
    from malpedia_flossed_plugin.ghidra import run
    from malpedia_flossed_plugin.ghidra.config import CATEGORY

    tool.getOptions(CATEGORY).setString("Service URL", service.url)
    ranked = []
    monkeypatch.setattr(run, "rank_families", lambda rows: ranked.append(rows) or [])
    script = script_of(tool, program, None, lambda: bool(ranked))
    run.run(script)
    assert ranked and script.printed == [f"Looking up strings at {service.url}"]


def test_a_failure_is_shown_with_a_title(tool, program, service, monkeypatch):
    from malpedia_flossed_plugin.core.lookup import LookupFailed
    from malpedia_flossed_plugin.ghidra import run
    from malpedia_flossed_plugin.ghidra.config import CATEGORY

    shown = []
    monkeypatch.setattr(run, "Msg", SimpleNamespace(showWarn=lambda *texts: shown.append(texts)))
    tool.getOptions(CATEGORY).setString("Service URL", service.url)
    service.failures = [(500, {}, b"")]
    run.run(script_of(tool, program, None))
    run.run(script_of(tool, None, None))
    assert [title for _, _, title, _ in shown] == [run.TITLE] * 2
    assert "HTTP 500" in shown[0][3]
    monkeypatch.setattr(run, "analyze", Mock(side_effect=LookupFailed("\u202e" * 1000)))
    run.run(script_of(tool, program, None))
    assert "\u202e" not in shown[2][3] and len(shown[2][3]) < 600


def test_a_program_closed_while_the_table_is_built(program, dialog, monkeypatch):
    from javax.swing import SwingUtilities

    from malpedia_flossed_plugin.core.strings import Row
    from malpedia_flossed_plugin.ghidra import table

    on_swing = []
    set_up = table._set_up
    monkeypatch.setattr(
        table,
        "_set_up",
        lambda *arguments: (
            on_swing.append(SwingUtilities.isEventDispatchThread()) or set_up(*arguments)
        ),
    )
    row = Row(0, "ASCII", "text", True, None, 100.0, 0)

    def is_cancelled():
        on_swing.append(SwingUtilities.isEventDispatchThread())
        return True

    table.show(dialog, [row], places(program), is_cancelled)
    assert not dialog.isShowing()
    assert on_swing == [True, True]


def test_a_cut_off_cell_shows_its_text_on_hovering(program, dialog):
    from java.awt.event import MouseEvent
    from javax.swing import SwingUtilities

    from malpedia_flossed_plugin.core.strings import Row
    from malpedia_flossed_plugin.ghidra.table import show

    text = "4d5a" * 100
    row = Row(0, "ASCII", text, True, None, 100.0, 0)
    show(dialog, [row], places(program), lambda: False)
    cells(dialog, 1)
    table = dialog.getTable()
    shown = []

    def hover():
        column = table.convertColumnIndexToView(table.getColumn("String").getModelIndex())
        cell = table.getCellRect(0, column, True)
        x, y = int(cell.getX()) + 5, int(cell.getY()) + 5
        event = MouseEvent(table, MouseEvent.MOUSE_MOVED, 0, 0, x, y, 0, False)
        shown.append(str(table.getToolTipText(event)))

    SwingUtilities.invokeAndWait(hover)
    assert "4d5a4d5a" in shown[0]
    assert any("ToolTipManager" in str(listener) for listener in table.getMouseListeners())


def test_a_lookup_keeps_its_settings(tool):
    from malpedia_flossed_plugin.ghidra.config import CATEGORY, load

    tool.getOptions(CATEGORY).setString("Service URL", "http://first")
    config, _ = load(tool)
    tool.getOptions(CATEGORY).setString("Service URL", "http://second")
    assert config.service_url == "http://first"


def test_only_a_string_too_long_to_look_up_is_shortened(tool):
    from malpedia_flossed_plugin.core.lookup import MAX_FIELD, Match
    from malpedia_flossed_plugin.core.strings import Row
    from malpedia_flossed_plugin.ghidra.table import COLUMNS

    text = "4" * MAX_FIELD
    row = Row(0, "ASCII", text, True, None, 100, 0)
    assert COLUMNS[0][2](row) == text
    assert COLUMNS[0][2](row._replace(text=text + "5")) == text + " …"
    text = "text\t" * (MAX_FIELD // 5)
    assert COLUMNS[0][2](row._replace(text=text)) == text.replace("\t", "\\t")
    names = ("\u202ea", "a" * MAX_FIELD)
    row = row._replace(match=Match(names, names, (), ()))
    for column in COLUMNS[3:5]:
        assert column[2](row).endswith("a …") and "\u202e" not in column[2](row)


@pytest.mark.parametrize("shown_first", [False, True])
def test_locations_follow_a_moved_program(tool, program, dialog, service, monkeypatch, shown_first):
    from ghidra.program.model.data import StringDataType, StructureDataType
    from ghidra.util.task import TaskMonitor

    from malpedia_flossed_plugin.core import strings
    from malpedia_flossed_plugin.ghidra.config import CATEGORY
    from malpedia_flossed_plugin.ghidra.run import run

    structure = StructureDataType("names", 0)
    for name in ("first", "second"):
        structure.add(StringDataType.dataType, 6, name, None)
    base = program.getMinAddress()
    transaction = program.startTransaction("structure")
    program.getMemory().setBytes(base.add(0x100), b"alpha\0bravo\0")
    program.getListing().createData(base.add(0x100), structure)
    program.endTransaction(transaction, True)

    def move():
        transaction = program.startTransaction("move")
        block = program.getMemory().getBlock(base)
        program.getMemory().moveBlock(block, base.add(0x20030), TaskMonitor.DUMMY)
        program.setImageBase(program.getImageBase().add(0x30), True)
        program.endTransaction(transaction, True)

    def look_up(*arguments):
        if not shown_first:
            move()
        return {}

    monkeypatch.setattr(strings, "look_up", look_up)
    options = tool.getOptions(CATEGORY)
    options.setString("Service URL", service.url)
    options.setBoolean("Show duplicates", True)
    run(script_of(tool, program, dialog))
    cells(dialog, 5)
    if shown_first:
        move()
    model = dialog.getTable().getModel()
    addresses = {str(model.getAddress(row)) for row in range(5)}
    assert addresses == {"00021060", "00021070", "00021080", "00021160", "00021166"}


@pytest.mark.parametrize("program", ["x86:LE:16:Real Mode"], indirect=True)
def test_locations_keep_the_segment_of_their_block(program):
    from ghidra.util.task import TaskMonitor

    from malpedia_flossed_plugin.ghidra.table import _items

    start = program.getAddressFactory().getAddress("2023:0000")
    transaction = program.startTransaction("move")
    memory = program.getMemory()
    memory.moveBlock(memory.getBlock(program.getMinAddress()), start, TaskMonitor.DUMMY)
    program.endTransaction(transaction, True)
    items, _ = _items(places(program, 2))
    assert str(items[1].getAddress()) == "2023:0001"


def test_the_first_of_equal_strings_is_shown(tool, program, dialog, service):
    from ghidra.program.model.data import TerminatedStringDataType
    from ghidra.util.task import TaskMonitor

    from malpedia_flossed_plugin.ghidra.config import CATEGORY
    from malpedia_flossed_plugin.ghidra.run import run

    transaction = program.startTransaction("blocks")
    memory = program.getMemory()
    for start in (0x300000000, 0x200000000):
        base = program.getMinAddress().getNewAddress(start)
        memory.createInitializedBlock(f"{start:x}", base, 0x100, 0, TaskMonitor.DUMMY, False)
        memory.setBytes(base, b"twice\0")
        program.getListing().createData(base, TerminatedStringDataType.dataType)
    program.endTransaction(transaction, True)
    tool.getOptions(CATEGORY).setString("Service URL", service.url)
    tool.getOptions(CATEGORY).setBoolean("Show duplicates", False)
    run(script_of(tool, program, dialog))
    shown = {row["String"]: row["Location"] for row in cells(dialog, 2)}
    assert shown == {"FIXME": "00001000", "twice": "200000000"}


def test_a_repeated_string_is_prepared_once(program):
    from java.lang import String

    from malpedia_flossed_plugin.core.strings import Row
    from malpedia_flossed_plugin.ghidra.table import _column, _items

    prepared = []
    row = Row(0, "ASCII", "text", True, None, 100.0, 0)
    _, positions = _items(places(program, 3))
    _column("String", String, lambda row: prepared.append(row) or row.text, [row] * 3, positions)
    assert len(prepared) == 1


def test_the_columns_keep_their_widths_in_any_order(dialog, program):
    from javax.swing import SwingUtilities

    from malpedia_flossed_plugin.core.strings import Row
    from malpedia_flossed_plugin.ghidra.table import WIDTHS, _set_widths, show

    row = Row(0, "ASCII", "text", True, None, 100.0, 0)
    show(dialog, [row], places(program), lambda: False)
    model = dialog.getTable().getColumnModel()
    columns = [model.getColumn(at) for at in range(model.getColumnCount())]

    def rearrange():
        for column in columns:
            column.setPreferredWidth(140)
        model.moveColumn(1, 3)
        _set_widths(model)

    SwingUtilities.invokeAndWait(rearrange)
    widths = {str(column.getHeaderValue()): column.getPreferredWidth() for column in columns}
    assert widths == WIDTHS


def test_a_cancel_while_counting_prints_nothing(tool, program, monkeypatch):
    from malpedia_flossed_plugin.ghidra import run

    cancelled = []

    class Rows(list):
        def __iter__(self):
            cancelled.append(True)
            return super().__iter__()

    monkeypatch.setattr(run, "analyze", lambda *arguments: Rows())
    monkeypatch.setattr(run, "rank_families", lambda rows: [])
    monkeypatch.setattr(run, "select", lambda rows, options: [])
    script = script_of(tool, program, None, lambda: bool(cancelled))
    script.askYesNo = lambda *arguments: True
    run.run(script)
    assert len(script.printed) == 1  # the message of the monitor


def test_the_script_leaves_the_path_as_it_was(tool):
    def fail():
        raise RuntimeError("no program")

    before = sys.path.copy()
    script = Path(__file__).parents[2] / "ghidra_scripts" / "MalpediaFlossed.py"
    with pytest.raises(RuntimeError, match="no program"):
        runpy.run_path(str(script), {"this": SimpleNamespace(getCurrentProgram=fail)})
    assert sys.path == before


def test_every_column_sorts(program, dialog):
    from docking.widgets.table import TableSortState

    from malpedia_flossed_plugin.core.lookup import Match
    from malpedia_flossed_plugin.core.strings import Row
    from malpedia_flossed_plugin.ghidra.table import COLUMNS, show

    count = 500
    rows = []
    for at in range(count):
        families = tuple(f"win.{at * number % 101}" for number in range(at % 5))
        match = Match(families, ("winapi",) * (at % 2), (), ()) if families else None
        rows.append(
            Row(
                at,
                ("ASCII", "UTF-16")[at % 2],
                f"{at * 7919 % count}",
                True,
                match,
                at % 90,
                0,
            )
        )
    show(dialog, rows, places(program, len(rows)), lambda: False)
    expected = sorted(rows, key=lambda row: (row.score, len(row.text)), reverse=True)

    def shows(name, values):
        table = dialog.getTable()
        titles = [str(table.getColumnName(at)) for at in range(table.getColumnCount())]
        column = titles.index(name)
        texts = [str(float(value) if name == "Score" else value) for value in values]
        return table.getRowCount() == count and texts == [
            str(table.getValueAt(at, column)) for at in range(count)
        ]

    wait_until(lambda: shows("String", [row.text for row in expected]))
    for name, _, value in COLUMNS:
        # Ghidra has hidden columns that share a name with these
        column = dialog.getTable().getColumn(name).getModelIndex()
        for ascending in (True, False):
            state = TableSortState.createDefaultSortState(column, ascending)
            dialog.setSortState(state)
            values = sorted(map(value, rows), reverse=not ascending)
            wait_until(lambda name=name, values=values: shows(name, values))


def test_a_second_column_sorts_equal_values(program, dialog):
    from docking.widgets.table import TableSortStateEditor

    from malpedia_flossed_plugin.core.strings import Row
    from malpedia_flossed_plugin.ghidra.table import show

    texts = ["bbb", "a", "dddd", "cc"]
    rows = [Row(at, "ASCII", text, True, None, 100.0, 0) for at, text in enumerate(texts)]
    show(dialog, rows, places(program, len(rows)), lambda: False)
    table = dialog.getTable()

    def shown():
        column = table.convertColumnIndexToView(table.getColumn("String").getModelIndex())
        return [str(table.getValueAt(row, column)) for row in range(table.getRowCount())]

    wait_until(lambda: shown() == ["dddd", "bbb", "cc", "a"])
    for ascending in (True, False):
        editor = TableSortStateEditor()
        editor.addSortedColumn(table.getColumn("Score").getModelIndex())
        editor.addSortedColumn(table.getColumn("String").getModelIndex())
        if not ascending:
            editor.flipColumnSortDirection(table.getColumn("String").getModelIndex())
        dialog.setSortState(editor.createTableSortState())
        wait_until(lambda up=ascending: shown() == sorted(texts, reverse=not up))


def test_an_unreadable_string_is_left_out(program):
    from ghidra.program.model.data import (
        PascalString255DataType,
        TerminatedStringDataType,
        TerminatedUnicode32DataType,
    )

    from malpedia_flossed_plugin.ghidra.backend import GhidraBackend

    transaction = program.startTransaction("strings")
    base = program.getMinAddress()
    memory, listing = program.getMemory(), program.getListing()
    memory.setBytes(base.add(0x100), b"??...\0")
    listing.createData(base.add(0x100), TerminatedStringDataType.dataType)
    listing.createData(base.add(0xFFF0), PascalString255DataType.dataType)
    memory.setByte(base.add(0xFFF0), 100)  # characters, more than there are
    memory.setBytes(base.add(0x200), "a\ud800\0".encode("utf-32-le", "surrogatepass"))
    listing.createData(base.add(0x200), TerminatedUnicode32DataType.dataType)
    program.endTransaction(transaction, True)
    backend = GhidraBackend(program)
    texts = [text for _, _, text in backend.Strings()]
    addresses = [str(block.getStart().add(offset)) for block, offset in backend.places]
    found = dict(zip(addresses, texts, strict=True))
    assert found["00001100"] == "??..."
    assert "00010ff0" not in found and "00001200" not in found


def wait_until(condition):
    end = time.monotonic() + 10
    while not condition():
        assert time.monotonic() < end
        time.sleep(0.1)
