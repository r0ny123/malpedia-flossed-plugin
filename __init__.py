"""Binary Ninja entry point, adapted from mcrit-plugin by r0ny123."""

try:
    import binaryninja  # noqa: F401
except ImportError:
    pass
else:
    from .malpedia_flossed_plugin.binja import register_plugin

    register_plugin()
