"""Tests how strings are read and shown, with stand-ins for Binary Ninja's module."""

import sys
import threading
from types import SimpleNamespace

import pytest

BASE = 0x1000
DATA = b"first\0" + "wide".encode("utf-16-le") + "ünï".encode()


class View:
    analysis_info = SimpleNamespace(state="idle")
    view = "Graph:PE"
    view_type = "PE"
    strings = (
        SimpleNamespace(start=BASE, length=5, type="ascii"),
        SimpleNamespace(start=BASE + 6, length=8, type="utf-16"),
        SimpleNamespace(start=BASE + 14, length=5, type="utf-8"),
    )
    derived_strings = (
        SimpleNamespace(location=SimpleNamespace(address=BASE + 2), value="stacked"),
        SimpleNamespace(location=None, value="nowhere"),
        SimpleNamespace(location=None, value="used twice"),
    )

    def get_derived_string_code_refs(self, string):
        places = {"used twice": (BASE + 9, BASE + 9, BASE + 7)}
        return iter([SimpleNamespace(address=at) for at in places.get(string.value, ())])

    def __init__(self, shown=()):
        self.shown = shown
        self.visited = []

    def read(self, address, size):
        return DATA[address - BASE :][:size]

    def navigate(self, view, address):
        self.visited.append((view, address))
        return address in self.shown


@pytest.fixture
def backend(monkeypatch):
    types = SimpleNamespace(
        AsciiString="ascii", Utf8String="utf-8", Utf16String="utf-16", Utf32String="utf-32"
    )
    states = SimpleNamespace(IdleState="idle", HoldState="hold")
    module = SimpleNamespace(AnalysisState=states, BinaryView=View, StringType=types)
    monkeypatch.setitem(sys.modules, "binaryninja", module)
    from malpedia_flossed_plugin.binja.backend import BinjaBackend

    yield BinjaBackend
    del sys.modules["malpedia_flossed_plugin.binja.backend"]


def test_strings(backend):
    found = list(backend(View()).Strings(lambda: False))
    assert found[:4] + sorted(found[4:]) == [
        (BASE, "ASCII", "first"),
        (BASE + 6, "UTF-16", "wide"),
        (BASE + 14, "UTF-8", "ünï"),
        (BASE + 2, "derived", "stacked"),
        (BASE + 7, "derived", "used twice"),
        (BASE + 9, "derived", "used twice"),
    ]


def test_a_short_read_is_repeated_or_left_out(backend):
    view = View()
    view.read = lambda address, size: DATA[address - BASE :][: size if size < 9 else 3]
    texts = [text for _, _, text in backend(view).Strings(lambda: False)]
    assert texts == ["first", "wide", "ünï", "stacked", "used twice", "used twice"]
    view.read = lambda address, size: DATA[address - BASE :][:5]
    texts = [text for _, _, text in backend(view).Strings(lambda: False)]
    assert texts == ["first", "ünï", "stacked", "used twice", "used twice"]


def test_the_wait_for_the_analysis_can_be_cancelled(backend, monkeypatch):
    view = View()
    view.analysis_info = SimpleNamespace(state="analyzing")
    monkeypatch.setattr(View, "strings", property(lambda view: pytest.fail("read the strings")))
    cancelled = threading.Event()

    def sleep(seconds):
        cancelled.set()
        view.analysis_info.state = "idle"

    module = sys.modules[backend.__module__]
    monkeypatch.setattr(module, "time", SimpleNamespace(sleep=sleep))
    assert list(backend(view).Strings(cancelled.is_set)) == []


def test_a_cancel_among_unreadable_strings_ends_the_collection(backend, monkeypatch):
    view, cancelled = View(), threading.Event()
    view.read = lambda address, size: cancelled.set() or b""
    monkeypatch.setattr(
        View, "derived_strings", property(lambda view: pytest.fail("read more strings"))
    )
    assert list(backend(view).Strings(cancelled.is_set)) == []


def test_data_opens_in_the_linear_view_if_the_graph_cannot_show_it(backend):
    view = View(shown=[BASE])
    backend(view).jump_to(BASE)
    assert view.visited == [("Graph:PE", BASE)]
    backend(view).jump_to(BASE + 6)
    assert view.visited[1:] == [("Graph:PE", BASE + 6), ("Linear:PE", BASE + 6)]
    view.view = "Types:PE"
    backend(view).jump_to(BASE)
    assert view.visited[3:] == [("Linear:PE", BASE)]


def test_a_string_with_many_references_is_read_once_and_can_be_cancelled(backend):
    class Value:
        reads = 0

        def __str__(self):
            Value.reads += 1
            return "shared"

    view, visited = View(), []

    def references(string):
        for address in range(100):
            visited.append(address)
            yield SimpleNamespace(address=address)

    view.strings, view.derived_strings = (), [SimpleNamespace(location=None, value=Value())]
    view.get_derived_string_code_refs = references
    assert len(list(backend(view).Strings(lambda: False))) == 100
    assert Value.reads == 1
    visited.clear()
    assert len(list(backend(view).Strings(lambda: len(visited) > 5))) == 5
    assert len(visited) == 6
