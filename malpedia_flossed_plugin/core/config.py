"""Settings shared by the IDA, Binary Ninja and Ghidra plugins.

Adapted from mcrit-plugin (https://github.com/familiary/mcrit-plugin) by r0ny123.
"""

from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlsplit

ICONS = Path(__file__).resolve().parents[2] / "icons"
PUBLIC_SERVICE = "https://strings.malpedia.io/api/query"


class Setting(NamedTuple):
    key: str
    type: str
    default: str | bool
    name: str
    documentation: str


# ida-settings has no number type, so the timeout is a string
SETTINGS = (
    Setting(
        "service_url",
        "string",
        PUBLIC_SERVICE,
        "Service URL",
        "Malpedia FLOSSed web service that the strings of the binary are sent to.",
    ),
    Setting(
        "request_timeout",
        "string",
        "30",
        "Request timeout (seconds)",
        "How long to wait for the service.",
    ),
    Setting(
        "auto_analyze",
        "boolean",
        False,
        "Analyze on open",
        "Send the strings to the service as soon as the panel opens, without asking first.",
    ),
)
_DEFAULTS = {setting.key: setting.default for setting in SETTINGS}


class FlossedConfig:
    def __init__(self, get_setting: Callable[[str], object] = _DEFAULTS.__getitem__):
        """get_setting reads the host's settings store and raises KeyError for an unknown key."""
        self._get_setting = get_setting

    def _get(self, key: str):
        try:
            value = self._get_setting(key)
        except (KeyError, AttributeError, ValueError, TypeError, RuntimeError):
            value = None
        return _DEFAULTS[key] if value is None or value == "" else value

    def snapshot(self) -> "FlossedConfig":
        """Return the current settings, unaffected by later changes."""
        return FlossedConfig({key: self._get(key) for key in _DEFAULTS}.__getitem__)

    @property
    def service_url(self) -> str:
        return str(self._get("service_url")).strip()

    @property
    def request_timeout(self) -> float:
        try:
            timeout = float(self._get("request_timeout"))
        except (ValueError, TypeError, OverflowError):
            timeout = 0
        return timeout if 0 < timeout <= 3600 else float(_DEFAULTS["request_timeout"])

    @property
    def auto_analyze(self) -> bool:
        value = self._get("auto_analyze")
        return (
            value.lower() in {"1", "true", "yes", "on"} if isinstance(value, str) else bool(value)
        )

    @property
    def uses_public_service(self) -> bool:
        try:
            hostname = urlsplit(self.service_url).hostname or ""
            return hostname.rstrip(".") == urlsplit(PUBLIC_SERVICE).hostname
        except ValueError:
            return False


PRIVACY_NOTICE = (
    f"The strings of this binary will be sent to {urlsplit(PUBLIC_SERVICE).hostname}.\n\n"
    "To keep them private, run your own service and set its address in the plugin's settings."
)
