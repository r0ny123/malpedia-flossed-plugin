import os
import sys
from pathlib import Path

from binaryninja import mainthread
from binaryninjaui import UIContext
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

sys.path.append(os.environ["FLOSSED_TESTS"])
import panel  # noqa: E402


def frame():
    context = UIContext.activeContext()
    return context and context.getCurrentViewFrame()


def start():
    if not frame():
        shown = [type(w).__name__ for w in QApplication.topLevelWidgets() if w.isVisible()]
        state = f"no open file in {len(UIContext.allContexts())} windows, shown: {shown}"
        Path(os.environ["FLOSSED_REPORT"]).write_text(state, encoding="utf-8")
        QTimer.singleShot(500, start)
        return
    panel.run(
        lambda: (
            UIContext.activeContext().globalActions().executeAction("Malpedia FLOSSed\\Show Panel")
        ),
        lambda: frame().getCurrentOffset(),
        lambda: os._exit(0),
    )


mainthread.execute_on_main_thread(start)
