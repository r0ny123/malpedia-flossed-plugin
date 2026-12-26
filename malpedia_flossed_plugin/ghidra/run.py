from ghidra.util import Msg

from ..core.config import PRIVACY_NOTICE
from ..core.lookup import LookupFailed
from ..core.strings import analyze, preview, rank_families, select
from .backend import GhidraBackend
from .config import load
from .table import show

TITLE = "Malpedia FLOSSed"


def run(script) -> None:
    """Runs on the script's own thread, so Ghidra stays usable during the lookup."""
    program = script.getCurrentProgram()
    if program is None:
        Msg.showWarn(None, None, TITLE, "Open a program first.")
        return
    config, options = load(script.getState().getTool())
    if config.uses_public_service and not config.auto_analyze:
        if not script.askYesNo(TITLE, PRIVACY_NOTICE + "\n\nContinue?"):
            return
    script.getMonitor().setMessage(f"Looking up strings at {config.service_url}")
    script.end(True)  # the script's transaction would block saving and undoing
    backend = GhidraBackend(program)
    is_cancelled = script.getMonitor().isCancelled
    try:
        rows = analyze(backend.Strings(), config, is_cancelled)
    except LookupFailed as error:
        if not is_cancelled():
            Msg.showWarn(None, None, TITLE, preview(str(error), 500))
        return
    ranking = rank_families(rows)
    shown = select(rows, options)
    known = sum(row.match is not None for row in rows)
    lines = [f"{len(shown)} shown, {known} known, {len(rows)} strings in total"]
    for entry in ranking[:20]:
        lines.append(
            f"{entry.score:>11.2f}  {preview(entry.family, 1000)} ({entry.strings} strings)"
        )
    if is_cancelled():
        return
    script.println("\n".join(lines))
    show(script.createTableChooserDialog(TITLE, None), shown, backend.places, is_cancelled)
