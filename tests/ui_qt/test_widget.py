import os
import threading
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
import shiboken6  # noqa: E402
from PySide6.QtCore import QEvent, QEventLoop, QPoint, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QAction, QColor, QKeyEvent, QKeySequence, QPalette  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from malpedia_flossed_plugin.core import lookup  # noqa: E402
from malpedia_flossed_plugin.core.config import FlossedConfig  # noqa: E402
from malpedia_flossed_plugin.ui_qt.widget import FlossedWidget  # noqa: E402


class Backend:
    def __init__(self):
        self.jumps = []

    def Strings(self, is_cancelled=None):
        yield 0x1000, "ASCII", "FIXME"
        yield 0x2000, "ASCII", "PRAGMA foreign_keys=OFF;"
        yield 0x3000, "UTF-8", "ünïcode\n"

    def jump_to(self, address):
        self.jumps.append(address)


def wait_until(condition):
    loop = QEventLoop()
    poll = QTimer(interval=5)
    poll.timeout.connect(lambda: condition() and loop.quit())
    poll.start()
    QTimer.singleShot(5000, loop.quit)
    loop.exec()
    assert condition()


@pytest.fixture
def application():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def widget(application, config):
    widget = FlossedWidget(Backend(), config, lambda: None)
    widget.analyze()
    wait_until(widget._analyze.isEnabled)
    yield widget
    widget.deleteLater()
    application.processEvents()


def cell(widget, row, column):
    return widget._model.index(row, column).data()


def test_analysis_fills_the_views(widget):
    assert [cell(widget, row, 0) for row in range(widget._model.rowCount())] == ["0x2000", "0x1000"]
    assert widget._status.text() == "2 shown, 2 known, 3 strings in total"
    assert widget._families.topLevelItemCount() > 1


def test_filter_sort_and_details(widget):
    widget._invalid.trigger()
    widget._table.sortByColumn(0, Qt.SortOrder.DescendingOrder)
    assert cell(widget, 0, 1) == "ünïcode\\n"
    widget._table.selectRow(2)
    assert "win.zeus" in widget._details.toPlainText()
    widget._search.setText("pragma")
    wait_until(lambda: widget._model.rowCount() == 1)


def test_double_click_jumps(widget):
    widget._table.selectRow(1)
    widget._table.doubleClicked.emit(widget._model.index(1, 0))
    assert widget._backend.jumps == [0x1000]


def test_a_failed_lookup_is_shown(widget, service):
    service.failures = [(429, {"Retry-After": "60"}, b"")]
    widget.analyze()
    wait_until(widget._analyze.isEnabled)
    assert "429" in widget._status.text()


def test_cancel(widget, monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(lookup, "_send", lambda *arguments: release.wait(5))
    assert not widget._cancel.isEnabled()
    widget.analyze()
    assert widget._cancel.isEnabled() and not widget._analyze.isEnabled()
    widget._cancel.trigger()
    wait_until(widget._analyze.isEnabled)
    release.set()
    assert not widget._cancel.isEnabled()
    assert widget._status.text() == "Cancelled"
    assert widget._model.rowCount() == 2


def test_a_double_click_starts_one_lookup(widget, monkeypatch):
    release, sent, send = threading.Event(), [], lookup._send

    def held(*arguments):
        sent.append(arguments)
        release.wait(5)
        return send(*arguments)

    monkeypatch.setattr(lookup, "_send", held)
    widget.resize(700, 500)
    widget.show()
    toolbar = widget.findChild(QtWidgets.QToolBar)
    place = toolbar.widgetForAction(widget._analyze).pos() + QPoint(10, 10)
    for _ in range(2):
        QTest.mouseClick(toolbar.childAt(place), Qt.MouseButton.LeftButton)
        QTest.qWait(100)  # the toolbar may move its buttons
    release.set()
    wait_until(widget._analyze.isEnabled)
    assert len(sent) == 1
    assert "2 known" in widget._status.text()


def test_closing_the_panel_cancels(application, config):
    asked = []
    backend = Backend()
    backend.Strings = lambda is_cancelled: asked.append(is_cancelled) or []
    widget = FlossedWidget(backend, config, lambda: None)
    widget.analyze()
    assert not asked[0]()
    shiboken6.delete(widget)
    assert asked[0]()


def test_only_one_lookup_runs_and_any_error_ends_it(widget):
    widget._backend.Strings = lambda is_cancelled: iter([None])
    widget.analyze()
    assert not widget._analyze.isEnabled()
    wait_until(widget._analyze.isEnabled)
    assert "TypeError" in widget._status.text()


def test_the_status_is_plain_text(widget):
    assert widget._status.textFormat() == Qt.TextFormat.PlainText


def test_the_public_service_is_only_used_after_the_notice(application, monkeypatch):
    buttons = QtWidgets.QMessageBox.StandardButton
    answers = [buttons.Cancel, buttons.Ok]
    monkeypatch.setattr(QtWidgets.QMessageBox, "information", lambda *arguments: answers.pop(0))
    widget = FlossedWidget(Backend(), FlossedConfig(), lambda: None)
    widget.analyze()
    assert widget._analyze.isEnabled()
    assert widget._task is None
    assert widget._may_send()
    assert widget._may_send()


def test_analyze_on_open_needs_no_click(application, service):
    settings = {"service_url": service.url, "request_timeout": "5", "auto_analyze": True}
    widget = FlossedWidget(Backend(), FlossedConfig(settings.__getitem__), lambda: None)
    wait_until(lambda: widget._model.rowCount() == 2)


@pytest.mark.parametrize("color", ["#101010", "#f0f0f0"])
def test_icons_follow_the_theme(widget, color):
    palette = widget.palette()
    palette.setColor(QPalette.ColorRole.WindowText, QColor(color))
    widget.setPalette(palette)
    for target in widget._icons:
        image = target.icon().pixmap(48, 48).toImage()
        pixels = [image.pixelColor(x, y) for x in range(48) for y in range(48)]
        assert {pixel.name() for pixel in pixels if pixel.alpha() == 255} == {color}


def test_minimum_score(widget):
    interval = widget._refresh_timer.interval()
    widget._score.setValue(96)
    wait_until(lambda: widget._model.rowCount() == 0)
    widget._score.setValue(0)
    wait_until(lambda: widget._model.rowCount() == 2)
    assert widget._refresh_timer.interval() == interval


def test_a_family_filters_the_strings(widget):
    item = widget._families.topLevelItem(0)
    widget._families.itemClicked.emit(item, 0)
    assert widget._search.text() == item.text(0)


def test_details_follow_the_table(widget):
    widget._invalid.trigger()
    widget._table.sortByColumn(0, Qt.SortOrder.DescendingOrder)
    widget._table.selectRow(0)
    details = widget._details.toPlainText()
    assert details.startswith("ünïcode\\n\n")
    assert details.endswith("Too long or not plain ASCII")
    widget._table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
    assert not widget._details.toPlainText()


def test_a_long_string_does_not_block(widget):
    row = widget._model.rows[0]._replace(text="4d5a" * 1_000_000, match=None)
    widget._details.resize(600, 200)
    widget.show()
    widget._model.set_rows([row, row._replace(text="short")])
    start = time.monotonic()
    widget._table.selectRow(0)
    widget._details.grab()
    widget._table.selectRow(1)
    assert time.monotonic() - start < 1


def test_the_details_show_the_start_of_a_long_string(widget):
    text = "4d5a" * 10_000
    widget._model.set_rows([widget._model.rows[0]._replace(text=text)])
    widget._table.selectRow(0)
    shown = widget._details.toPlainText().splitlines()[0]
    assert shown == text[:20_000] + " …"


def test_a_failure_to_read_the_strings_leaves_the_panel_usable(widget):
    def fail(is_cancelled):
        raise RuntimeError("no strings")

    widget._backend.Strings = fail
    with pytest.raises(RuntimeError):
        widget.analyze()
    assert widget._analyze.isEnabled() and not widget._cancel.isEnabled()


@pytest.mark.parametrize("key", [Qt.Key.Key_A, Qt.Key.Key_C])
def test_the_host_does_not_get_the_shortcuts_of_the_details(application, widget, key):
    event = QKeyEvent(QEvent.Type.ShortcutOverride, key, Qt.KeyboardModifier.ControlModifier)
    event.ignore()
    assert widget.eventFilter(widget._details, event) and event.isAccepted()


@pytest.mark.parametrize("host_has_the_shortcut", [False, True])
def test_copy(application, widget, host_has_the_shortcut):
    window = QtWidgets.QMainWindow()
    window.setCentralWidget(widget)
    if host_has_the_shortcut:
        action = QAction("Copy", window)
        action.setShortcut(QKeySequence.StandardKey.Copy)
        action.triggered.connect(lambda: application.clipboard().setText("host"))
        window.menuBar().addMenu("Edit").addAction(action)
    window.show()
    window.activateWindow()
    application.clipboard().clear()
    widget._table.selectRow(0)
    widget._table.setFocus()
    QTest.keyClick(widget._table, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    assert application.clipboard().text() == widget._model.rows[0].text
    application.clipboard().clear()
    next(action for action in widget._table.actions() if "Copy" in action.text()).trigger()
    assert application.clipboard().text() == widget._model.rows[0].text
    widget._details.selectAll()
    widget._details.setFocus()
    QTest.keyClick(widget._details, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    assert application.clipboard().text() == widget._details.toPlainText()
    widget.setParent(None)
