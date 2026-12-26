"""Adapted from mcrit-plugin (https://github.com/familiary/mcrit-plugin) by r0ny123."""

import os
import weakref

import ida_idaapi
import ida_kernwin

TITLE = "Malpedia FLOSSed"
ICON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons", "flossed_color.png")


class FlossedForm(ida_kernwin.PluginForm):
    def OnCreate(self, form) -> None:
        from PySide6.QtGui import QIcon
        from PySide6.QtWidgets import QVBoxLayout

        from malpedia_flossed_plugin.ida.backend import IdaBackend, Moves, Undo
        from malpedia_flossed_plugin.ida.config import config
        from malpedia_flossed_plugin.ui_qt.widget import FlossedWidget

        # without these references Qt deletes the widget's menu; FormToPySideWidget fails before 9.5
        self._parent = self.FormToPyQtWidget(form)
        self._parent.setWindowIcon(QIcon(ICON))
        self._widget = FlossedWidget(IdaBackend(), config, edit_settings)
        moves = Moves(self._widget.relocate)
        self._hooks = moves, Undo(moves)
        for hooks in self._hooks:
            hooks.hook()
        layout = QVBoxLayout(self._parent)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._widget)

    def OnClose(self, form) -> None:
        import shiboken6

        for hooks in self._hooks:
            hooks.unhook()
        # IDA would keep it with all strings
        shiboken6.delete(self._widget)


def edit_settings() -> None:
    from malpedia_flossed_plugin.ida.config import config, save_setting

    form = ida_kernwin.Form(
        f"""STARTITEM 0
BUTTON YES* Save
{TITLE} settings

<Service URL              :{{url}}>
<Request timeout (seconds):{{timeout}}>
<Send the strings as soon as the panel opens, without asking:{{auto}}>{{flags}}>
""",
        {
            "url": ida_kernwin.Form.StringInput(value=config.service_url, swidth=50),
            "timeout": ida_kernwin.Form.StringInput(value=f"{config.request_timeout:g}", swidth=10),
            "flags": ida_kernwin.Form.ChkGroupControl(("auto",), value=int(config.auto_analyze)),
        },
    )
    form.Compile()
    try:
        if form.Execute() == ida_kernwin.ASKBTN_YES:
            # off until the rest is saved, in case that fails
            save_setting("auto_analyze", False)
            save_setting("service_url", form.url.value)
            save_setting("request_timeout", form.timeout.value)
            save_setting("auto_analyze", bool(form.flags.value))
    except Exception as error:
        ida_kernwin.warning(f"Cannot save the settings: {error}")
    finally:
        form.Free()


class Action(ida_kernwin.action_handler_t):
    def __init__(self, handler):
        super().__init__()
        self._handler = handler

    def activate(self, context) -> int:
        self._handler()
        return 1

    def update(self, context) -> int:
        return ida_kernwin.AST_ENABLE_ALWAYS


def show_panel() -> None:
    if plugmod := _current_plugmod and _current_plugmod():
        plugmod.run(0)


# a weak reference, so that a closed database can release its plugmod
_current_plugmod = None
ACTIONS = (
    ("malpedia_flossed:open", TITLE, show_panel, "View/Open subviews/Strings"),
    ("malpedia_flossed:settings", f"{TITLE} settings...", edit_settings, "Edit/Plugins/"),
)


def register_actions(plugmod) -> None:
    """Runs for every database; registering fails, as it should, once the actions exist."""
    global _current_plugmod
    _current_plugmod = weakref.ref(plugmod)
    icon = ida_kernwin.load_custom_icon(ICON)
    for name, label, handler, menu in ACTIONS:
        if ida_kernwin.register_action(
            ida_kernwin.action_desc_t(name, label, Action(handler), None, None, icon)
        ):
            ida_kernwin.attach_action_to_menu(menu, name, ida_kernwin.SETMENU_APP)


class FlossedPlugmod(ida_idaapi.plugmod_t):
    def __init__(self):
        super().__init__()
        self._form = None
        register_actions(self)

    def run(self, argument) -> bool:
        if ida_kernwin.find_widget(TITLE) is None:
            self._form = FlossedForm()
        # like the Strings window, Escape would otherwise throw the results away
        options = ida_kernwin.WOPN_PERSIST | ida_kernwin.WOPN_NOT_CLOSED_BY_ESC
        return self._form.Show(TITLE, options=options)


class FlossedPlugin(ida_idaapi.plugin_t):
    flags = ida_idaapi.PLUGIN_MULTI
    comment = "Look up strings in Malpedia FLOSSed"
    help = comment
    wanted_name = TITLE
    wanted_hotkey = "Ctrl-Shift-Y"

    def init(self):
        return FlossedPlugmod() if ida_kernwin.is_idaq() else None


def PLUGIN_ENTRY():
    return FlossedPlugin()
