"""Adapted from mcrit-plugin (https://github.com/familiary/mcrit-plugin) by r0ny123."""

import json

from binaryninja import Settings, log_error

from ..core.config import SETTINGS, FlossedConfig

GROUP = "malpediaflossed"


def register_settings() -> None:
    settings = Settings()
    settings.register_group(GROUP, "Malpedia FLOSSed")
    for setting in SETTINGS:
        properties = {
            "title": setting.name,
            "type": setting.type,
            "default": setting.default,
            "description": setting.documentation,
            "ignore": ["SettingsProjectScope", "SettingsResourceScope"],
        }
        if not settings.register_setting(f"{GROUP}.{setting.key}", json.dumps(properties)):
            log_error(f"Cannot register the setting {GROUP}.{setting.key}", "Malpedia FLOSSed")


def _get_setting(key: str):
    settings = Settings()
    name = f"{GROUP}.{key}"
    if not settings.contains(name):
        raise KeyError(key)
    return settings.get_bool(name) if key == "auto_analyze" else settings.get_string(name)


config = FlossedConfig(_get_setting)
