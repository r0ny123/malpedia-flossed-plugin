"""Runs the installed plugin in the IDA that IDA_INSTALL_DIR names."""

import os
from pathlib import Path

import pytest
import tool

if "IDA_INSTALL_DIR" not in os.environ:
    pytest.skip("IDA_INSTALL_DIR is not set", allow_module_level=True)


def test_panel(tmp_path, service, stuck):
    ida = Path(os.environ["IDA_INSTALL_DIR"], "ida")
    driver = Path(__file__).with_name("driver.py")
    tool.start([ida, "-A", f"-S{driver}"], tmp_path, service, stuck)
