import time
from collections.abc import Callable, Iterator

from binaryninja import AnalysisState, BinaryView, StringType

TYPES = {
    StringType.AsciiString: "ASCII",
    StringType.Utf8String: "UTF-8",
    StringType.Utf16String: "UTF-16",
    StringType.Utf32String: "UTF-32",
}
CHUNK = 1 << 16


class BinjaBackend:
    STEP = "Waiting for the analysis to end, then looking up strings"

    def __init__(self, view: BinaryView):
        self._view = view

    def Strings(self, is_cancelled: Callable[[], bool]) -> Iterator[tuple[int, str, str]]:
        view = self._view
        ended = (AnalysisState.IdleState, AnalysisState.HoldState)
        while not is_cancelled() and view.analysis_info.state not in ended:
            time.sleep(0.2)
        if is_cancelled():
            return
        # a read takes longer than everything else about a string, so neighbours share one
        chunk, base = b"", 0
        for string in view.strings:
            offset, size = string.start - base, string.length
            if not 0 <= offset <= len(chunk) - size:
                base, offset = string.start, 0
                chunk = view.read(base, max(CHUNK, size))
                if len(chunk) < size and len(chunk := view.read(base, size)) < size:
                    if is_cancelled():
                        return
                    continue
            kind = TYPES.get(string.type, "")
            # Binary Ninja finds little-endian strings only, whatever the architecture
            encoding = f"{kind}-LE" if kind in ("UTF-16", "UTF-32") else "UTF-8"
            yield string.start, kind, chunk[offset : offset + size].decode(encoding, "replace")
        if is_cancelled():
            return
        for string in view.derived_strings:
            if is_cancelled():
                return
            places = (
                [string.location] if string.location else view.get_derived_string_code_refs(string)
            )
            text, seen = str(string.value), set()
            for place in places:
                if is_cancelled():
                    return
                if place.address not in seen:
                    seen.add(place.address)
                    yield place.address, "derived", text

    def jump_to(self, address: int) -> None:
        view = self._view
        # the graph shows code only, and the types view claims to have moved
        if view.view.startswith("Types:") or not view.navigate(view.view, address):
            view.navigate(f"Linear:{view.view_type}", address)
