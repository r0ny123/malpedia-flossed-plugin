import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QEventLoop, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QColor, QPalette  # noqa: E402

from malpedia_flossed_plugin.core.config import FlossedConfig  # noqa: E402
from malpedia_flossed_plugin.ui_qt.widget import FlossedWidget  # noqa: E402


class Backend:
    def __init__(self):
        self.jumps = []

    def Strings(self):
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


def test_the_public_service_is_only_used_after_the_notice(application, monkeypatch):
    buttons = QtWidgets.QMessageBox.StandardButton
    answers = [buttons.Cancel, buttons.Ok]
    monkeypatch.setattr(QtWidgets.QMessageBox, "information", lambda *arguments: answers.pop(0))
    widget = FlossedWidget(Backend(), FlossedConfig(), lambda: None)
    assert not widget._may_send()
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
