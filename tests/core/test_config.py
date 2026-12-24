import json
import re

import pytest
from conftest import ROOT

from malpedia_flossed_plugin.core.config import SETTINGS, FlossedConfig

IDA = ROOT / "malpedia_flossed_plugin" / "ida"
MANIFEST = json.loads((IDA / "ida-plugin.json").read_text(encoding="utf-8"))["plugin"]


def config(**settings):
    return FlossedConfig(settings.__getitem__)


def test_defaults():
    defaults = FlossedConfig()
    assert defaults.service_url == "https://strings.malpedia.io/api/query"
    assert defaults.request_timeout == 30
    assert defaults.auto_analyze is False
    assert defaults.uses_public_service


@pytest.mark.parametrize("value", ["", "soon", "0", "-1", "nan", "inf", None, [], 10**400])
def test_an_unusable_timeout_falls_back_to_the_default(value):
    assert config(request_timeout=value).request_timeout == 30


def test_values_are_converted():
    assert config(request_timeout="2.5").request_timeout == 2.5
    assert config(auto_analyze="true").auto_analyze is True
    assert config(service_url=" http://localhost/ ").service_url == "http://localhost/"
    assert config(service_url="").service_url == config().service_url
    assert config(auto_analyze="false").auto_analyze is False
    assert not config(service_url="http://127.0.0.1:8000/api/query").uses_public_service
    assert not config(service_url="http://[::1/api/query").uses_public_service
    assert config(service_url="https://STRINGS.malpedia.io/api/query/").uses_public_service


def test_ida_manifest_declares_the_same_settings():
    declared = [
        tuple(entry[key] for key in ("key", "type", "default", "name", "documentation"))
        for entry in MANIFEST["settings"]
    ]
    assert declared == [tuple(setting) for setting in SETTINGS]


def test_ida_versions_agree():
    source = (IDA / "config.py").read_text(encoding="utf-8")
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    released = re.findall(r"^## \[(\d[^\]]*)\]", changelog, re.MULTILINE)
    assert re.search(r'^VERSION = "(.+)"$', source, re.MULTILINE)[1] == MANIFEST["version"]
    assert released[:1] in ([], [MANIFEST["version"]])


def test_binary_ninja_plugin_needs_no_packages():
    metadata = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
    assert re.fullmatch(r"\d+\.\d+\.\d+", metadata["version"])
    assert metadata["dependencies"] == {}
    assert not (ROOT / "requirements.txt").exists()


def test_a_snapshot_ignores_later_changes():
    settings = {"service_url": "http://first", "request_timeout": "3"}
    config = FlossedConfig(settings.__getitem__)
    snapshot = config.snapshot()
    settings.update(service_url="http://second", request_timeout="7")
    assert (snapshot.service_url, snapshot.request_timeout) == ("http://first", 3)
    assert (config.service_url, config.request_timeout) == ("http://second", 7)
