import os
import sys

from binaryninja import mainthread
from binaryninjaui import UIContext
from PySide6.QtCore import QTimer

sys.path.append(os.environ["FLOSSED_TESTS"])
import panel  # noqa: E402


def frame():
    context = UIContext.activeContext()
    return context and context.getCurrentViewFrame()


def start():
    if not frame():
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
