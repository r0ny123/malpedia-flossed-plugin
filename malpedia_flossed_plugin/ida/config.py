"""Adapted from mcrit-plugin (https://github.com/familiary/mcrit-plugin) by r0ny123."""

import ida_settings

from ..core.config import FlossedConfig

try:
    from hcli.lib.ida.plugin.exceptions import PluginNotInstalledError
except ImportError:
    PluginNotInstalledError = RuntimeError

VERSION = "1.0.0"
PLUGIN_NAME = "malpedia-flossed"


def _get_setting(key: str):
    try:
        return ida_settings.get_plugin_setting(PLUGIN_NAME, key)
    except PluginNotInstalledError as error:
        raise KeyError(key) from error


def save_setting(key: str, value: str | bool) -> None:
    ida_settings.set_plugin_setting(PLUGIN_NAME, key, value)


config = FlossedConfig(_get_setting)
