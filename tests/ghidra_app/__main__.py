"""Runs the tests beside the event loop that macOS needs on the main thread to show windows."""

import os
import sys
import threading
from pathlib import Path

import pytest
from pyghidra.launcher import _run_mac_app


def run():
    status = pytest.main([str(Path(__file__).parent)])
    sys.stdout.flush()
    os._exit(status)


if sys.platform == "darwin":
    threading.Thread(target=run).start()
    _run_mac_app()
else:
    run()
