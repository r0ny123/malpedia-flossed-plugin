"""Checks the panel in the real IDA and Binary Ninja. Runs in the tool, not in pytest."""

import os
import traceback
from pathlib import Path

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication


def run(show, cursor, leave, rebase=None) -> None:
    try:
        check(show, cursor, rebase)
        report = "passed"
    except Exception:
        report = traceback.format_exc()
    Path(os.environ["FLOSSED_REPORT"]).write_text(report, encoding="utf-8")
    leave()


def check(show, cursor, rebase=None) -> None:
    show()
    wait_until(lambda: panels())
    panel = panels()[0]
    if configured := os.environ.get("FLOSSED_CONFIGURED"):
        assert panel._config.service_url == configured, "the settings are not used"
    analyze(panel, "FLOSSED_SERVICE")
    wait_until(panel._analyze.isEnabled)
    rows = {row.text: row for row in panel._rows}
    assert rows["FIXME"].match and rows["PRAGMA foreign_keys=OFF;"].match, panel._status.text()
    assert rows["PRAGMA foreign_keys=OFF;"].type == "UTF-16"

    texts = [row.text for row in panel._model.rows]
    panel._table.selectRow(texts.index("FIXME"))
    panel._jump()
    wait_until(lambda: cursor() == rows["FIXME"].address)
    if rebase:
        rebase(0x1000)
        panel._jump()
        wait_until(lambda: cursor() == rows["FIXME"].address + 0x1000)

    analyze(panel, "FLOSSED_STUCK")
    wait_until(panel._cancel.isEnabled)
    panel._cancel.trigger()
    wait_until(panel._analyze.isEnabled, seconds=5)
    assert panel._status.text().startswith("Cancelled")
    assert [row.text for row in panel._model.rows] == texts


def analyze(panel, variable: str) -> None:
    settings = {
        "service_url": os.environ[variable],
        "request_timeout": "60",
        "auto_analyze": False,
    }
    panel._config = type(panel._config)(settings.__getitem__)
    panel._analyze.trigger()


def panels():
    widgets = QApplication.allWidgets()
    return [w for w in widgets if type(w).__name__ == "FlossedWidget" and w.isVisible()]


def wait_until(condition, seconds=30) -> None:
    loop = QEventLoop()
    poll = QTimer(interval=50)
    poll.timeout.connect(lambda: condition() and loop.quit())
    poll.start()
    QTimer.singleShot(seconds * 1000, loop.quit)
    loop.exec()
    assert condition()
