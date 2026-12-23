"""Runs the plugin in the Binary Ninja that BN_INSTALL_DIR names, with the license in BN_LICENSE."""

import json
import os
from pathlib import Path

import pytest
import tool

if "BN_INSTALL_DIR" not in os.environ:
    pytest.skip("BN_INSTALL_DIR is not set", allow_module_level=True)
ROOT = Path(__file__).parents[2]


def test_panel(tmp_path, service, stuck):
    user = tmp_path / "user"
    (user / "plugins").mkdir(parents=True)
    (user / "plugins" / "malpedia-flossed-plugin").symlink_to(ROOT, target_is_directory=True)
    settings = {
        "malpediaflossed.service_url": "http://127.0.0.1:9/",
        "network.enableUpdates": False,
        "ui.allowWelcome": False,
    }
    (user / "settings.json").write_text(json.dumps(settings))
    (user / "plugins" / "driver.py").write_text(Path(__file__).with_name("driver.py").read_text())
    command = [Path(os.environ["BN_INSTALL_DIR"], "binaryninja"), "-n", "-e"]
    tool.start(command, tmp_path, service, stuck, BN_USER_DIRECTORY=str(user))
