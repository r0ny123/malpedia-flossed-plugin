"""Adapted from mcrit-plugin (https://github.com/familiary/mcrit-plugin) by r0ny123."""

# binaryninjaui has to come before PySide6, so that Binary Ninja's own copy is used
from binaryninjaui import (
    Menu,
    SettingsView,
    Sidebar,
    SidebarContextSensitivity,
    SidebarWidget,
    SidebarWidgetLocation,
    SidebarWidgetType,
    UIAction,
    UIActionHandler,
    UIContext,
    UIContextNotification,
    getMonospaceFont,
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication, QVBoxLayout

from ..core.config import ICONS
from ..ui_qt.widget import TITLE, FlossedWidget
from .backend import BinjaBackend
from .config import GROUP, config


class FlossedSidebar(SidebarWidget):
    def __init__(self, view):
        super().__init__(TITLE)
        self._widget = FlossedWidget(
            BinjaBackend(view), config, _open_settings, getMonospaceFont(self)
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._widget)
        self._file = view.file

    def end(self, file) -> None:
        import shiboken6

        if self._file == file:
            shiboken6.delete(self._widget)
            self._file = self._widget = None


class Closing(UIContextNotification):
    """Binary Ninja keeps the sidebars of closed files, and a lookup would go on."""

    def OnAfterCloseFile(self, context, file, frame) -> None:
        if any(window.getTabForFile(file) for window in UIContext.allContexts()):
            return
        for widget in QApplication.allWidgets():
            if isinstance(widget, FlossedSidebar):
                widget.end(file.getMetadata())


class FlossedSidebarType(SidebarWidgetType):
    def __init__(self):
        # Binary Ninja draws the white parts in the color of its theme
        icon = QImage(str(ICONS / "flossed.png"))
        icon.invertPixels()
        painter = QPainter(icon)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOver)
        painter.fillRect(icon.rect(), Qt.GlobalColor.black)
        painter.end()
        super().__init__(icon, TITLE)

    def createWidget(self, frame, view):
        return FlossedSidebar(view) if view else None

    def defaultLocation(self):
        return SidebarWidgetLocation.RightContent

    def contextSensitivity(self):
        return SidebarContextSensitivity.PerViewTypeSidebarContext


def _show_panel(context) -> None:
    ui_context = context.context or UIContext.activeContext()
    if ui_context and ui_context.sidebar():
        ui_context.sidebar().activate(TITLE)


def _open_settings(context=None) -> None:
    ui_context = context and context.context or UIContext.activeContext()
    if ui_context:
        ui_context.globalActions().executeAction("Settings")
        window = ui_context.mainWindow()
        for widget in QApplication.allWidgets():
            if isinstance(widget, SettingsView) and widget.window() == window:
                widget.setSearchFilter(GROUP)


closing = Closing()


def register() -> None:
    UIContext.registerNotification(closing)
    Sidebar.addSidebarWidgetType(FlossedSidebarType())
    for name, handler in (("Show Panel", _show_panel), ("Settings...", _open_settings)):
        action = f"{TITLE}\\{name}"
        UIAction.registerAction(action)
        UIActionHandler.globalActions().bindAction(action, UIAction(handler))
        Menu.mainMenu("Plugins").addAction(action, TITLE)
