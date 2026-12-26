"""Tests the launcher of the real tools with a stand-in that reports a success."""

import sys

import pytest
import tool

STAND_IN = "import os, sys; open(os.environ['FLOSSED_REPORT'], 'w').write('passed'); "


@pytest.mark.skipif(sys.platform != "linux", reason="the tools are tested on Linux")
@pytest.mark.parametrize(
    ("end", "message"),
    [("", ""), ("sys.exit(7)", "status 7"), ("import time; time.sleep(9)", "still running")],
)
def test_only_a_clean_end_passes(monkeypatch, tmp_path, service, stuck, end, message):
    monkeypatch.setattr(tool, "TIMEOUT", 0.3 if "sleep" in end else 9)
    command = [sys.executable, "-c", STAND_IN + end]
    if message:
        with pytest.raises(AssertionError, match=message):
            tool.start(command, tmp_path, service, stuck)
    else:
        tool.start(command, tmp_path, service, stuck)
