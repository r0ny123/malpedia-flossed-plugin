"""Settings under Edit > Tool Options > Malpedia FLOSSed.

Adapted from mcrit-plugin (https://github.com/familiary/mcrit-plugin) by r0ny123.
"""

from ..core.config import SETTINGS, FlossedConfig
from ..core.strings import Filter

CATEGORY = "Malpedia FLOSSed"
FILTERS = {
    "Minimum score": "min_score",
    "Show invalid strings": "invalid",
    "Show potential trash strings": "trash",
    "Show duplicates": "duplicates",
}


def load(tool) -> tuple[FlossedConfig, Filter]:
    from ghidra.framework.options import OptionType
    from java.lang import Boolean, Integer

    options = tool.getOptions(CATEGORY)
    names = {setting.key: setting.name for setting in SETTINGS}
    for setting in SETTINGS:
        if setting.type == "boolean":
            kind, default = OptionType.BOOLEAN_TYPE, Boolean(setting.default)
        else:
            kind, default = OptionType.STRING_TYPE, setting.default
        text = setting.documentation.replace("as soon as the panel opens", "when the script runs")
        options.registerOption(setting.name, kind, default, None, text)
    defaults = Filter()
    shown = {}
    for name, field in FILTERS.items():
        default = getattr(defaults, field)
        if field == "min_score":
            kind, boxed, read = OptionType.INT_TYPE, Integer(default), options.getInt
        else:
            kind, boxed, read = OptionType.BOOLEAN_TYPE, Boolean(default), options.getBoolean
        options.registerOption(name, kind, boxed, None, "Applies the next time the script runs.")
        shown[field] = read(name, default)

    def get_setting(key: str):
        if key == "auto_analyze":
            return bool(options.getBoolean(names[key], False))
        return str(options.getString(names[key], ""))

    return FlossedConfig(get_setting).snapshot(), Filter(**shown)
