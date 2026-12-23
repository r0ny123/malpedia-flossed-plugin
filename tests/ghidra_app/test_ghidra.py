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


def test_script(tool, program, dialog, service):
    from malpedia_flossed_plugin.ghidra.config import CATEGORY
    from malpedia_flossed_plugin.ghidra.run import run

    printed = []
    script = SimpleNamespace(
        getCurrentProgram=lambda: program,
        getState=lambda: SimpleNamespace(getTool=lambda: tool),
        getMonitor=lambda: SimpleNamespace(setMessage=printed.append, isCancelled=lambda: False),
        end=lambda commit: None,
        println=printed.append,
        popup=printed.append,
        createTableChooserDialog=lambda title, executor: dialog,
    )
    options = tool.getOptions(CATEGORY)
    options.setString("Service URL", service.url)
    options.setBoolean("Show duplicates", True)
    run(script)
    assert "3 shown, 3 known, 3 strings in total" in printed
    rows = cells(dialog, 3)
    assert [row["String"] for row in rows] == ["FIXME"] * 3
    assert {row["Location"] for row in rows} == {"00001000", "00001010", "00001020"}
    assert "win.zeus" in rows[0]["Family names"]
    assert service.requests == ['"FIXME"']


def test_many_rows_are_sorted_by_score(program, dialog):
    from malpedia_flossed_plugin.core.strings import Row
    from malpedia_flossed_plugin.ghidra.table import show

    base = program.getMinAddress()
    count = 3000
    rows = [Row(at, "ASCII", f"string {at}", True, None, at * 7 % 90, 0) for at in range(count)]
    show(dialog, rows, {at: base.add(at) for at in range(count)})
    for _ in range(20):
        shown = [(float(row["Score"]), len(row["String"])) for row in cells(dialog, count)]
        if shown == sorted(shown, reverse=True):
            break
        time.sleep(0.25)
    else:
        pytest.fail("not sorted")
