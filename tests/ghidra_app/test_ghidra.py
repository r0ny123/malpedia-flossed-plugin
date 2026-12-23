"""Runs the script in a real Ghidra, if GHIDRA_INSTALL_DIR names one. Needs a display."""

import os
import sys
import time
from types import SimpleNamespace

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
def program(tool):
    from ghidra.program.database import ProgramDB
    from ghidra.program.model.data import TerminatedStringDataType, TerminatedUnicodeDataType
    from ghidra.program.model.lang import LanguageID
    from ghidra.program.util import DefaultLanguageService
    from ghidra.util.task import TaskMonitor
    from java.lang import Object

    language = DefaultLanguageService.getLanguageService().getLanguage(
        LanguageID("x86:LE:64:default")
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
    run(script)
    assert script.ended == [True]
    assert "3 shown, 3 known, 3 strings in total" in script.printed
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


def test_every_column_sorts(program, dialog):
    from docking.widgets.table import TableSortState

    from malpedia_flossed_plugin.core.lookup import Match
    from malpedia_flossed_plugin.core.strings import Row
    from malpedia_flossed_plugin.ghidra.table import COLUMNS, show

    base = program.getMinAddress()
    count = 500
    rows = []
    for at in range(count):
        families = tuple(f"win.{at * number % 101}" for number in range(at % 5))
        match = Match(families, ("winapi",) * (at % 2), (), ()) if families else None
        rows.append(
            Row(at, ("ASCII", "UTF-16")[at % 2], f"{at * 7919 % count}", True, match, at % 90, 0)
        )
    show(dialog, rows, {at: base.add(at) for at in range(count)})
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


def wait_until(condition):
    end = time.monotonic() + 10
    while not condition():
        assert time.monotonic() < end
        time.sleep(0.1)
