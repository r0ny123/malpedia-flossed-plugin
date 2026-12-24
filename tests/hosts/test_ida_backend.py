"""Tests how strings are read, with stand-ins for IDA's modules."""

import sys
from types import SimpleNamespace

import pytest

BASE = 0x1000
C, C_16, DECOMPILER = 0, 1, 0x10
UTF_16_WITH_ENCODING = C_16 | 1 << 24
DATA = b"first\0" + "wide".encode("utf-16-le") + b"\0\0" + "ünï".encode() + b"\0"
ITEMS = [
    (BASE, 6, C, "first"),
    (BASE + 6, 10, UTF_16_WITH_ENCODING, "wide"),
    (BASE + 16, 6, C, "ünï"),
    (BASE + 2, 4, DECOMPILER, "http://decompiled.example"),
]


class Strings:
    size = len(ITEMS)

    def __getitem__(self, index):
        return ITEMS[index][3]


@pytest.fixture
def ida(monkeypatch):
    calls = []
    options = SimpleNamespace(strtypes=[C], minlen=5)

    def get_strlist_item(info, index):
        info.ea, info.length, info.type, _ = ITEMS[index]
        return True

    def get_strlit_contents(address, length, strtype):
        content = DATA[address - BASE :][:length]
        encoding = "utf-16-le" if strtype & 0xFF == C_16 else "utf-8"
        return content.decode(encoding).rstrip("\0").encode()

    modules = {
        "ida_bytes": {
            "get_bytes": lambda address, size: DATA[address - BASE :][:size],
            "get_strlit_contents": get_strlit_contents,
        },
        "ida_kernwin": {
            "find_widget": lambda title: None,
            "jumpto": calls.append,
            "hide_wait_box": lambda: None,
            "refresh_chooser": lambda title: calls.append("refresh"),
            "show_wait_box": lambda text: None,
        },
        "ida_nalt": {
            "STRTYPE_C": C,
            "STRTYPE_C_16": C_16,
            "STRTYPE_DECOMP": DECOMPILER,
            "encoding_from_strtype": lambda strtype: "UTF-8",
            "get_imagebase": lambda: BASE,
            "get_str_type_code": lambda strtype: strtype & 0xFF,
        },
        "ida_strlist": {
            "build_strlist": lambda: calls.append("build"),
            "clear_strlist": lambda: calls.append("clear"),
            "get_strlist_item": get_strlist_item,
            "get_strlist_options": lambda: options,
            "string_info_t": SimpleNamespace,
        },
        "idautils": {"Strings": Strings},
    }
    for name, members in modules.items():
        monkeypatch.setitem(sys.modules, name, SimpleNamespace(**members))
    monkeypatch.delitem(sys.modules, "malpedia_flossed_plugin.ida.backend", raising=False)
    yield SimpleNamespace(calls=calls, options=options)
    sys.modules.pop("malpedia_flossed_plugin.ida.backend", None)


def test_strings(ida):
    from malpedia_flossed_plugin.ida.backend import IdaBackend

    assert IdaBackend().Strings() == [
        (BASE, "ASCII", "first"),
        (BASE + 6, "UTF-16", "wide"),
        (BASE + 16, "UTF-8", "ünï"),
        (BASE + 2, "derived", "http://decompiled.example"),
    ]
    assert (ida.options.strtypes, ida.options.minlen) == ([C], 5)


@pytest.mark.parametrize(("window", "calls"), [(None, ["clear"]), ("w", ["build", "refresh"])])
def test_an_open_strings_window_never_finds_the_list_cleared(ida, monkeypatch, window, calls):
    from malpedia_flossed_plugin.ida.backend import IdaBackend

    monkeypatch.setattr(sys.modules["ida_kernwin"], "find_widget", lambda title: window)
    IdaBackend().Strings()
    assert ida.calls == calls


def test_jumps_follow_a_rebased_program(ida, monkeypatch):
    from malpedia_flossed_plugin.ida.backend import IdaBackend

    backend = IdaBackend()
    backend.Strings()
    monkeypatch.setattr(sys.modules["ida_nalt"], "get_imagebase", lambda: 0x5000)
    monkeypatch.setattr(
        sys.modules[IdaBackend.__module__], "_read", lambda strings: [(0x5006, "", "")]
    )
    backend.Strings()  # the panel keeps the previous rows if this lookup fails
    for address in (BASE + 6, 0x5006):
        backend.jump_to(address)
        assert ida.calls[-1] == 0x5006


def test_any_failure_to_read_the_settings_means_the_defaults(monkeypatch):
    def fail(*arguments):
        raise OSError("damaged")

    monkeypatch.setitem(sys.modules, "ida_settings", SimpleNamespace(get_plugin_setting=fail))
    monkeypatch.delitem(sys.modules, "malpedia_flossed_plugin.ida.config", raising=False)
    from malpedia_flossed_plugin.ida.config import config

    assert config.request_timeout == 30
    sys.modules.pop("malpedia_flossed_plugin.ida.config")
