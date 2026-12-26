import gc
import os
import sys
import threading
import time
import weakref

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
import shiboken6  # noqa: E402
from PySide6.QtCore import QEvent, QEventLoop, QModelIndex, QPoint, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QAction, QColor, QFont, QFontMetrics, QKeyEvent, QKeySequence, QPalette  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from malpedia_flossed_plugin.core import lookup  # noqa: E402
from malpedia_flossed_plugin.core.config import FlossedConfig  # noqa: E402
from malpedia_flossed_plugin.core.lookup import Match  # noqa: E402
from malpedia_flossed_plugin.core.strings import rank_families  # noqa: E402
from malpedia_flossed_plugin.ui_qt import widget as panel  # noqa: E402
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
    application.sendPostedEvents(widget, QEvent.Type.DeferredDelete)


def cell(widget, row, column):
    return widget._model.index(row, column).data()


def test_analysis_fills_the_views(widget):
    assert widget._model.data(QModelIndex()) is None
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
    assert widget._status.text().startswith("Cancelled\nPrevious result: 2 shown")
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
    widget._show_message("garbage" * 9999)
    assert len(widget._status.text()) < 700


def test_the_strings_stay_readable(application, config):
    font = QFont(application.font().family(), 40)
    widget = FlossedWidget(Backend(), config, lambda: None, font)
    widget.resize(500, 500)
    widget.show()
    assert widget._table.columnWidth(widget._model.STRING) >= 100
    assert widget._table.verticalHeader().defaultSectionSize() > QFontMetrics(font).height()
    shiboken6.delete(widget)


def test_the_public_service_is_only_used_after_the_notice(application, monkeypatch):
    buttons = QtWidgets.QMessageBox.StandardButton
    answers = [buttons.Cancel, buttons.Ok]
    monkeypatch.setattr(QtWidgets.QMessageBox, "exec", lambda box: answers.pop(0))
    monkeypatch.setattr(lookup, "_send", lambda *arguments: pytest.fail("sent"))
    widget = FlossedWidget(Backend(), FlossedConfig(), lambda: None)
    widget.analyze()
    assert widget._analyze.isEnabled()
    assert widget._status.text() == "Not analyzed yet"
    assert widget._may_send(FlossedConfig())
    assert widget._may_send(FlossedConfig())


def test_the_notice_appears_when_the_public_service_replaces_a_private_one(
    application, service, monkeypatch
):
    asked = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "exec", lambda box: asked.append(box.text()) or 0)
    settings = {"service_url": service.url, "request_timeout": "5", "auto_analyze": True}
    widget = FlossedWidget(Backend(), FlossedConfig(settings.__getitem__), lambda: None)
    wait_until(lambda: widget._model.rowCount() == 2)
    assert not asked
    settings.update(service_url="", auto_analyze=False)
    widget.analyze()
    assert len(asked) == 1 and widget._analyze.isEnabled()


def test_the_panel_may_be_deleted_while_the_notice_is_open(application, monkeypatch):
    unhandled = []
    monkeypatch.setattr(sys, "excepthook", lambda *error: unhandled.append(error))
    widget = FlossedWidget(Backend(), FlossedConfig(), lambda: None)
    QTimer.singleShot(50, lambda: shiboken6.delete(widget))
    widget.analyze()
    assert not shiboken6.isValid(widget) and not unhandled


def test_analyze_on_open_needs_no_click_or_notice(application, monkeypatch):
    sent = []
    monkeypatch.setattr(lookup, "_send", lambda *arguments: sent.append(arguments) or b"")
    monkeypatch.setattr(QtWidgets.QMessageBox, "exec", lambda box: pytest.fail("asked"))
    widget = FlossedWidget(Backend(), FlossedConfig({"auto_analyze": True}.get), lambda: None)
    wait_until(lambda: sent and widget._analyze.isEnabled())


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
    assert widget._search.text() == f"family:{item.text(0)}"
    wait_until(lambda: not widget._refresh_timer.isActive())
    assert widget._model.rows
    assert all(item.text(0) in row.match.families for row in widget._model.rows)


def test_details_follow_the_table(widget):
    widget._invalid.trigger()
    widget._table.sortByColumn(0, Qt.SortOrder.DescendingOrder)
    widget._table.selectRow(0)
    details = widget._details.toPlainText()
    assert details.startswith("ünïcode\\n\n")
    assert details.endswith("Too long or not plain ASCII")
    widget._table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
    assert widget._selected().address == 0x3000
    assert widget._details.toPlainText() == details
    widget._invalid.trigger()
    assert not widget._selected() and not widget._details.toPlainText()


def test_the_selected_one_of_two_equal_strings_stays_selected(widget):
    row = widget._model.rows[0]
    copies = [row._replace(address=address) for address in (1, 2, 3)]
    widget._model.set_rows(copies)
    widget._table.selectRow(1)
    selected = widget._selected()
    widget._table.sortByColumn(0, Qt.SortOrder.DescendingOrder)
    widget._table.sortByColumn(1, Qt.SortOrder.AscendingOrder)
    assert widget._selected() is selected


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
    text = "4d5a" * 20_000
    widget._model.set_rows([widget._model.rows[0]._replace(text=text)])
    widget._table.selectRow(0)
    shown = widget._details.toPlainText().splitlines()[0]
    assert shown == text[:40_000] + " …"


@pytest.mark.parametrize("stage", ["strings", "thread"])
def test_a_failure_to_start_leaves_the_panel_usable(widget, monkeypatch, stage):
    def fail(*arguments):
        raise RuntimeError("cannot start")

    with monkeypatch.context() as patch:
        if stage == "strings":
            patch.setattr(widget._backend, "Strings", fail)
        else:
            patch.setattr(threading.Thread, "start", fail)
        widget.analyze()
    assert "cannot start" in widget._status.text()
    assert not widget._cancel.isEnabled()
    widget._analyze.trigger()
    wait_until(widget._analyze.isEnabled)
    assert widget._status.text().startswith("2 shown")


def test_a_lookup_keeps_its_settings(application, service, monkeypatch):
    settings = {"service_url": service.url, "request_timeout": "5"}
    started, resume, sent = threading.Event(), threading.Event(), []
    send = lookup._send

    def strings(is_cancelled):
        started.set()
        resume.wait(5)
        yield 0x1000, "ASCII", "FIXME"

    def record(body, url, timeout):
        sent.append((url, timeout))
        return send(body, service.url, 5)

    monkeypatch.setattr(lookup, "_send", record)
    backend = Backend()
    backend.Strings = strings
    widget = FlossedWidget(backend, FlossedConfig(settings.__getitem__), lambda: None)
    widget.analyze()
    started.wait(5)
    settings.update(service_url="http://other", request_timeout="7")
    resume.set()
    wait_until(widget._analyze.isEnabled)
    widget.analyze()
    wait_until(widget._analyze.isEnabled)
    assert sent == [(service.url, 5), ("http://other", 7)]


def test_a_cancel_while_ranking_keeps_the_previous_result(widget, monkeypatch):
    ranking, resume = threading.Event(), threading.Event()

    def rank(rows):
        ranking.set()
        resume.wait(5)
        return []

    monkeypatch.setattr(panel, "rank_families", rank)
    widget._backend.Strings = lambda is_cancelled: []
    widget.analyze()
    ranking.wait(5)
    widget._cancel.trigger()
    resume.set()
    wait_until(widget._analyze.isEnabled)
    assert widget._status.text().startswith("Cancelled")
    assert widget._model.rowCount() == 2


def test_an_error_after_a_cancel_is_no_failure(widget):
    def strings(is_cancelled):
        while not is_cancelled():
            time.sleep(0.01)
        raise RuntimeError("the binary was closed")
        yield

    widget._backend.Strings = strings
    widget.analyze()
    widget._cancel.trigger()
    wait_until(widget._analyze.isEnabled)
    assert widget._status.text().startswith("Cancelled")


def test_a_filter_does_not_hide_a_failure(widget, service):
    service.failures = [(500, {}, b"")]
    widget.analyze()
    wait_until(widget._analyze.isEnabled)
    widget._trash.trigger()
    assert "HTTP 500" in widget._status.text()
    assert "Previous result: 2 shown" in widget._status.text()


def test_a_closed_panel_does_not_analyze_on_open(application, service, monkeypatch):
    unhandled = []
    monkeypatch.setattr(sys, "excepthook", lambda *error: unhandled.append(error))
    settings = {"service_url": service.url, "auto_analyze": True}
    backend, read = Backend(), []
    backend.Strings = lambda is_cancelled: read.append(True) or []
    widget = FlossedWidget(backend, FlossedConfig(settings.__getitem__), lambda: None)
    shiboken6.delete(widget)
    application.processEvents()
    assert not read and not unhandled


@pytest.mark.parametrize("key", [Qt.Key.Key_Return, Qt.Key.Key_Enter])
def test_enter_jumps_even_if_the_host_uses_the_key(application, widget, key):
    window = QtWidgets.QMainWindow()
    window.setCentralWidget(widget)
    action = QAction("Other", window)
    action.setShortcut(QKeySequence(key))
    window.menuBar().addMenu("Edit").addAction(action)
    window.show()
    window.activateWindow()
    assert QTest.qWaitForWindowActive(window)
    widget._table.selectRow(1)
    widget._table.setFocus()
    QTest.keyClick(widget._table, key)
    assert widget._backend.jumps == [0x1000]
    widget.setParent(None)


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


def test_a_start_by_hand_replaces_the_one_on_open(application, monkeypatch):
    release, started, sent = threading.Event(), [], []

    def strings(is_cancelled):
        started.append(is_cancelled)
        release.wait(5)
        yield 0x1000, "ASCII", "FIXME"

    monkeypatch.setattr(lookup, "_send", lambda *arguments: sent.append(arguments))
    backend = Backend()
    backend.Strings = strings
    config = FlossedConfig({"service_url": "http://private", "auto_analyze": True}.get)
    widget = FlossedWidget(backend, config, lambda: None)
    widget.show()
    widget.analyze()
    QTest.qWait(50)
    widget._cancel.trigger()
    release.set()
    wait_until(widget._analyze.isEnabled)
    QTest.qWait(50)
    assert (len(started), sent) == (1, [])
    shiboken6.delete(widget)


@pytest.mark.parametrize("fails", [False, True])
def test_the_panel_may_be_deleted_while_the_host_collects(application, config, monkeypatch, fails):
    def strings(is_cancelled):
        shiboken6.delete(widget)
        if fails:
            raise RuntimeError("closed")
        return []

    backend = Backend()
    backend.Strings = strings
    widget = FlossedWidget(backend, config, lambda: None)
    widget.analyze()
    assert not shiboken6.isValid(widget)


def test_enter_with_another_modifier_belongs_to_the_host(application, widget):
    window = QtWidgets.QMainWindow()
    window.setCentralWidget(widget)
    used = []
    action = QAction("Host", window, shortcut=QKeySequence("Ctrl+Return"))
    action.triggered.connect(lambda: used.append("host"))
    window.addAction(action)
    window.show()
    window.activateWindow()
    assert QTest.qWaitForWindowActive(window)
    widget._table.selectRow(0)
    widget._table.setFocus()
    QTest.keyClick(widget._table, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    assert (used, widget._backend.jumps) == (["host"], [])
    QTest.keyClick(widget._table, Qt.Key.Key_Enter, Qt.KeyboardModifier.KeypadModifier)
    assert widget._backend.jumps == [0x2000]
    widget.setParent(None)


def test_typing_in_the_table_filters(widget):
    widget.show()
    widget.activateWindow()
    assert QTest.qWaitForWindowActive(widget)
    widget._table.setFocus()
    QTest.keyClicks(QtWidgets.QApplication.focusWidget(), "p")
    QTest.keyClicks(QtWidgets.QApplication.focusWidget(), "ragma")
    assert widget._search.text() == "pragma"
    widget._table.setFocus()
    QTest.keyClick(widget._table, Qt.Key.Key_Space)
    assert widget._search.text() == "pragma"


def test_a_filter_is_never_cut_off(widget):
    text = "4" * 200_000
    widget._search.setText(text)
    assert widget._search.text() == text


def test_the_details_tell_an_escape_from_a_control_character(widget):
    details = []
    for text in ("a\nb", "a\\nb"):
        row = panel.Row(0, "ASCII", text, True, None, 100.0, 0)
        widget._show_results(([row], []))
        widget._table.selectRow(0)
        details.append(widget._details.toPlainText().splitlines())
    assert details[0][0] == details[1][0] == "a\\nb"
    assert details[0] != details[1]


def test_a_replaced_result_is_released(widget):
    class Text(str):
        pass

    text = Text("text")
    gone = weakref.ref(text)
    for value in (text, "other"):
        widget._show_results(([panel.Row(0, "ASCII", value, True, None, 100.0, 0)], []))
        widget._table.selectRow(0)
    del text, value
    gc.collect()
    assert gone() is None


@pytest.mark.parametrize("change", ["cancel", "setting"])
def test_an_automatic_start_that_is_outdated_stays_away(application, monkeypatch, change):
    settings = {"service_url": "http://private", "auto_analyze": True}
    backend, ended = Backend(), threading.Event()

    def strings(is_cancelled):
        while not is_cancelled():
            time.sleep(0.001)
        yield 0x1000, "ASCII", "FIXME"

    backend.Strings = strings
    monkeypatch.setattr(lookup, "_send", lambda *arguments: pytest.fail("sent the strings"))
    failed = panel._explain
    monkeypatch.setattr(panel, "_explain", lambda error: ended.set() or failed(error))
    widget = FlossedWidget(backend, FlossedConfig(settings.get), lambda: None)
    if change == "cancel":
        widget.analyze()
        widget._cancel.trigger()
        assert ended.wait(5)
    else:
        settings["auto_analyze"] = False
    QTest.qWait(50)
    assert widget._analyze.isEnabled() and not widget._rows
    assert widget._status.text() == ("Cancelled" if change == "cancel" else "Not analyzed yet")
    shiboken6.delete(widget)


def test_a_clicked_family_stays_one_after_the_next_lookup(widget, monkeypatch):
    widget._families.itemClicked.emit(widget._families.topLevelItem(0), 0)
    text = widget._search.text()
    monkeypatch.setattr(
        panel, "_analyze_and_rank", lambda *arguments: ([row._replace(text=text)], [])
    )
    row = widget._rows[0]._replace(match=None, trash_score=0)
    widget.analyze()
    wait_until(widget._analyze.isEnabled)
    assert widget._model.rowCount() == 0
    widget._search.setText(text[:-1])
    wait_until(lambda: widget._model.rowCount() == 1)


def test_names_from_the_service_cannot_disguise_or_block(widget):
    name, long = "win.\u202eevil\nforged", "x" * 200_000
    row = widget._rows[0]
    row = row._replace(match=Match((name, long), (name, long), (name, long), (name, long)))
    widget._show_results(([row], rank_families([row])))
    widget._table.selectRow(0)
    shown = [widget._families.topLevelItem(at).text(0) for at in range(2)]
    shown += [cell(widget, 0, 4), widget._details.toPlainText().replace("\n", "")]
    for text in shown:
        assert "\u202e" not in text and "\n" not in text and len(text) < 200_000
    assert r"win.\u202eevil\nforged" in shown[2]
    item = widget._families.findItems("evil", Qt.MatchFlag.MatchContains)[0]
    widget._families.itemClicked.emit(item, 0)
    assert widget._search.text().startswith("family:win.\u202eevil")


def test_the_rows_follow_moved_strings(widget, monkeypatch):
    widget._table.selectRow(1)
    widget.relocate(lambda address: address + 0x100)
    assert [cell(widget, row, 0) for row in range(2)] == ["0x2100", "0x1100"]
    widget._jump()
    assert widget._backend.jumps == [0x1100]

    release, send = threading.Event(), lookup._send
    monkeypatch.setattr(lookup, "_send", lambda *a: release.wait(5) and send(*a))
    widget.analyze()
    widget.relocate(lambda address: address + 0x200)
    assert [cell(widget, row, 0) for row in range(2)] == ["0x2300", "0x1300"]
    release.set()
    wait_until(widget._analyze.isEnabled)
    assert [cell(widget, row, 0) for row in range(2)] == ["0x2200", "0x1200"]
