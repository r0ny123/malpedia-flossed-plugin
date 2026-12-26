import os
import sys

import ida_auto
import ida_kernwin
import ida_pro
import ida_segment
from PySide6.QtCore import QTimer

sys.path.append(os.environ["FLOSSED_TESTS"])
import panel  # noqa: E402

ida_auto.auto_wait()
# IDA's windows are complete once this script has ended
QTimer.singleShot(
    1000,
    lambda: panel.run(
        lambda: ida_kernwin.process_ui_action("malpedia_flossed:open"),
        ida_kernwin.get_screen_ea,
        lambda: ida_pro.qexit(0),
        lambda distance: ida_segment.rebase_program(distance, ida_segment.MSF_FIXONCE),
    ),
)
