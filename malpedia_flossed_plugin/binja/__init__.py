import binaryninja


def register_plugin() -> None:
    from .config import register_settings

    register_settings()
    if binaryninja.core_ui_enabled():
        from .sidebar import register

        register()
