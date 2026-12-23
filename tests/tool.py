"""Starts the real IDA or Binary Ninja for a test."""

import contextlib
import os
import subprocess
from pathlib import Path

SOURCE = """
const char *first = "FIXME";
const unsigned short *second = u"PRAGMA foreign_keys=OFF;";
int main(void) { return first[0] + second[0]; }
"""


def start(command, folder, service, stuck, **environment):
    """Runs in pytest: starts the tool with a small program and fails unless the panel passes."""
    program = folder / "program"
    compiler = ["cc", "-x", "c", "-", "-o", program]
    subprocess.run(compiler, input=SOURCE, text=True, check=True)
    report = folder / "report"
    environment = {
        **os.environ,
        "NO_PROXY": "127.0.0.1",
        "QT_QPA_PLATFORM": "xcb",
        "FLOSSED_REPORT": str(report),
        "FLOSSED_SERVICE": service.url,
        "FLOSSED_STUCK": f"http://127.0.0.1:{stuck.getsockname()[1]}/",
        "FLOSSED_TESTS": str(Path(__file__).parent),
        **environment,
    }
    # neither the output, which names the owner of the license, nor a traceback with the
    # environment may reach the log
    with contextlib.suppress(subprocess.TimeoutExpired):
        subprocess.run([*command, program], env=environment, timeout=60, capture_output=True)
    result = report.read_text(encoding="utf-8") if report.exists() else "the tool reported nothing"
    if result != "passed":
        raise AssertionError(result)
