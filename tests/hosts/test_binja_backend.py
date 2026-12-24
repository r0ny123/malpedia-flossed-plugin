"""Tests how strings are read and shown, with stand-ins for Binary Ninja's module."""

import sys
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
    )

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
    assert list(backend(View()).Strings(lambda: False)) == [
        (BASE, "ASCII", "first"),
        (BASE + 6, "UTF-16", "wide"),
        (BASE + 14, "UTF-8", "ünï"),
        (BASE + 2, "derived", "stacked"),
    ]


def test_a_short_read_is_repeated_or_left_out(backend):
    view = View()
    view.read = lambda address, size: DATA[address - BASE :][: size if size < 9 else 3]
    texts = [text for _, _, text in backend(view).Strings(lambda: False)]
    assert texts == ["first", "wide", "ünï", "stacked"]
    view.read = lambda address, size: DATA[address - BASE :][:5]
    texts = [text for _, _, text in backend(view).Strings(lambda: False)]
    assert texts == ["first", "ünï", "stacked"]


def test_the_wait_for_the_analysis_can_be_cancelled(backend, monkeypatch):
    monkeypatch.setattr(View, "analysis_info", SimpleNamespace(state="analyzing"))
    answers = iter([False, True])
    assert list(backend(View()).Strings(lambda: next(answers))) == []


def test_data_opens_in_the_linear_view_if_the_graph_cannot_show_it(backend):
    view = View(shown=[BASE])
    backend(view).jump_to(BASE)
    assert view.visited == [("Graph:PE", BASE)]
    backend(view).jump_to(BASE + 6)
    assert view.visited[1:] == [("Graph:PE", BASE + 6), ("Linear:PE", BASE + 6)]
