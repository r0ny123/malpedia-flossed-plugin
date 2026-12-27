"""Tests how strings are read, with stand-ins for IDA's modules."""

import importlib
import sys
from types import SimpleNamespace

import pytest

from malpedia_flossed_plugin.core.config import FlossedConfig

BASE = 0x1000
C, C_16, DECOMPILER = 0, 1, 0x10
UTF_16_WITH_ENCODING = C_16 | 1 << 24
DATA = b"first\0" + "wide".encode("utf-16-le") + b"\0\0" + "ünï".encode() + b"\0"
ITEMS = [
    (BASE, 6, C, "first"),
    (BASE + 8, 8, UTF_16_WITH_ENCODING, "wide"),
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
            "get_flags": lambda address: address,
            "has_xref": lambda flags: False,
            "get_item_size": lambda address: 2,
            "get_strlit_contents": get_strlit_contents,
            "is_strlit": lambda flags: flags == BASE + 6,  # IDA took "w" for a string
        },
        "ida_ida": {"f_MACHO": 25, "inf_get_filetype": lambda: 25},
        "ida_idp": {"IDB_Hooks": object, "IDP_Hooks": object},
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


@pytest.mark.parametrize(
    ("module", "name", "value"),
    [("ida_ida", "inf_get_filetype", 11), ("ida_bytes", "has_xref", True)],
)
def test_a_short_string_before_a_whole_one_stays_apart(ida, monkeypatch, module, name, value):
    from malpedia_flossed_plugin.ida.backend import IdaBackend

    monkeypatch.setattr(sys.modules[module], name, lambda *_: value)
    assert IdaBackend().Strings()[1] == (BASE + 8, "UTF-16", "ide")


@pytest.mark.parametrize(("window", "calls"), [(None, ["clear"]), ("w", ["build", "refresh"])])
def test_an_open_strings_window_never_finds_the_list_cleared(ida, monkeypatch, window, calls):
    from malpedia_flossed_plugin.ida.backend import IdaBackend

    monkeypatch.setattr(sys.modules["ida_kernwin"], "find_widget", lambda title: window)
    IdaBackend().Strings()
    assert ida.calls == calls


def test_addresses_follow_moved_segments(ida, monkeypatch):
    from malpedia_flossed_plugin.ida.backend import Moves, Undo

    reported = []
    moves = Moves(reported.append)
    moves.allsegs_moved([])  # IDA refused the move
    assert not reported
    # at once: the second segment takes the place of the first
    info = [
        SimpleNamespace(_from=0x2000, size=0x1000, to=0x1000),
        SimpleNamespace(_from=0x1000, size=0x800, to=0x9000),
    ]
    moves.allsegs_moved(info)
    before = [0xFFF, 0x1000, 0x17FF, 0x1800, 0x2000, 0x2FFF, 0x3000]
    after = [0xFFF, 0x9000, 0x97FF, 0x1800, 0x1000, 0x1FFF, 0x3000]
    assert [reported[0](address) for address in before] == after
    monkeypatch.setattr(sys.modules["ida_nalt"], "get_imagebase", lambda: BASE + 0x100)
    for _ in range(2):
        Undo(moves).ev_ending_undo("Rebase", True)
    assert len(reported) == 2 and reported[1](0x2000) == 0x2100
    monkeypatch.setattr(sys.modules["ida_nalt"], "get_imagebase", lambda: BASE + 0x200)
    moves.allsegs_moved(info)
    Undo(moves).ev_ending_undo("Rename", True)
    assert len(reported) == 3


def test_a_failed_refresh_of_the_strings_window_closes_the_wait_box(ida, monkeypatch):
    from malpedia_flossed_plugin.ida.backend import IdaBackend

    def fail(title):
        raise RuntimeError("refresh")

    window = sys.modules["ida_kernwin"]
    monkeypatch.setattr(window, "find_widget", lambda title: "w")
    monkeypatch.setattr(window, "refresh_chooser", fail)
    monkeypatch.setattr(window, "hide_wait_box", lambda: ida.calls.append("hide"))
    with pytest.raises(RuntimeError, match="refresh"):
        IdaBackend().Strings()
    assert ida.calls[-1] == "hide"


def test_settings_that_cannot_be_saved_never_start_a_lookup(monkeypatch):
    stored = {"service_url": "http://one", "request_timeout": "30", "auto_analyze": True}

    def save(name, value):
        if name == "request_timeout":
            raise OSError("read-only")
        stored[name] = value

    class Form:
        StringInput = ChkGroupControl = lambda *arguments, value, **options: SimpleNamespace(
            value=value
        )

        def __init__(self, text, controls):
            self.url, self.timeout, self.flags = controls.values()
            self.Compile = self.Free = lambda: None

        def Execute(self):
            self.url.value = "http://two"
            return 1

    warnings = []
    window = SimpleNamespace(
        ASKBTN_YES=1, Form=Form, PluginForm=object, action_handler_t=object, warning=warnings.append
    )
    settings = SimpleNamespace(config=FlossedConfig(stored.get), save_setting=save)
    monkeypatch.setitem(sys.modules, "ida_kernwin", window)
    monkeypatch.setitem(
        sys.modules,
        "ida_idaapi",
        SimpleNamespace(plugin_t=object, plugmod_t=object, PLUGIN_MULTI=1),
    )
    monkeypatch.setitem(sys.modules, "malpedia_flossed_plugin.ida.config", settings)
    name = "malpedia_flossed_plugin.ida.ida_malpedia_flossed"
    monkeypatch.delitem(sys.modules, name, raising=False)
    importlib.import_module(name).edit_settings()
    sys.modules.pop(name)
    assert warnings and not stored["auto_analyze"]


def test_any_failure_to_read_the_settings_means_the_defaults(monkeypatch):
    def fail(*arguments):
        raise OSError("damaged")

    monkeypatch.setitem(sys.modules, "ida_settings", SimpleNamespace(get_plugin_setting=fail))
    monkeypatch.delitem(sys.modules, "malpedia_flossed_plugin.ida.config", raising=False)
    from malpedia_flossed_plugin.ida.config import config

    assert config.request_timeout == 30
    sys.modules.pop("malpedia_flossed_plugin.ida.config")
