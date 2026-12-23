"""Adapted from mcrit-plugin (https://github.com/familiary/mcrit-plugin) by r0ny123."""

import subprocess
import sys

from conftest import ROOT


def test_core_only_needs_the_standard_library():
    code = (
        "import sys, malpedia_flossed_plugin.core.strings;"
        "loaded = {name.partition('.')[0] for name in sys.modules};"
        "print(*(loaded - sys.stdlib_module_names - {'__main__'}))"
    )
    command = [sys.executable, "-S", "-c", code]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=True)
    assert set(result.stdout.split()) == {"malpedia_flossed_plugin"}
