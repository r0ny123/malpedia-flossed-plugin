# Look up the strings of the current program in Malpedia FLOSSed.
# @author Daniel Plohmann, r0ny123
# @category Malpedia
# @menupath Tools.Malpedia FLOSSed
# @keybinding ctrl shift Y
# @toolbar ../icons/flossed_color.png
# @runtime PyGhidra

import os
import sys

PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PLUGIN_ROOT not in sys.path:
    sys.path.insert(0, PLUGIN_ROOT)

from malpedia_flossed_plugin.ghidra.run import run  # noqa: E402

run(this)  # noqa: F821 - provided by PyGhidra
