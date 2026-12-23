import importlib.util
import json
import re
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def load(path):
    spec = importlib.util.spec_from_file_location(Path(path).stem, ROOT / "scripts" / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_ida_archive(tmp_path):
    names = load("ida/package_plugin.py").package(tmp_path / "ida.zip")
    assert {"ida-plugin.json", "ida_malpedia_flossed.py", "icons/flossed_color.png"} <= set(names)
    assert not [name for name in names if "/binja/" in name or "/ghidra/" in name]
    assert zipfile.ZipFile(tmp_path / "ida.zip").namelist() == names


def test_ghidra_archive(tmp_path):
    load("ghidra/package_extension.py").package(tmp_path / "ghidra.zip", "12.2")
    archive = zipfile.ZipFile(tmp_path / "ghidra.zip")
    names = archive.namelist()
    assert "MalpediaFLOSSed/ghidra_scripts/MalpediaFlossed.py" in names
    assert not [name for name in names if re.search(r"/(ida|binja|ui_qt|__pycache__)/", name)]
    folders = {f"{Path(name).parent.as_posix()}/" for name in names} - {"./"}
    assert folders <= set(names)
    properties = archive.read("MalpediaFLOSSed/extension.properties").decode()
    assert "\nversion=12.2\n" in properties


def test_manifests_declare_the_settings_of_the_core():
    from malpedia_flossed_plugin.core.config import SETTINGS

    path = ROOT / "malpedia_flossed_plugin" / "ida" / "ida-plugin.json"
    declared = json.loads(path.read_text(encoding="utf-8"))["plugin"]["settings"]
    assert [
        (entry["key"], entry["type"], entry["default"], entry["name"]) for entry in declared
    ] == [(setting.key, setting.type, setting.default, setting.name) for setting in SETTINGS]


@pytest.mark.parametrize(
    ("tag", "problem"),
    [
        ("ida-v1.2.3", None),
        ("ida-v1.2.4", "does not match"),
        ("v1.2.3", "does not start"),
        ("ida-v1.2", "is not"),
    ],
)
def test_release_guard(tmp_path, tag, problem):
    pytest.importorskip("tomllib")
    guard = load("ida/release_guard.py")
    manifest = tmp_path / "malpedia_flossed_plugin" / "ida" / "ida-plugin.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text('{\n  "plugin": {\n    "version": "1.2.3",\n    "x": 0\n  }\n}\n')
    (tmp_path / "CHANGELOG.md").write_text("## [Unreleased]\n\n## [1.2.3] - 2027-01-01\n\n- New\n")
    notes = tmp_path / "notes.md"
    arguments = ["--tag", tag, "--root", str(tmp_path), "--notes", str(notes)]
    if problem:
        with pytest.raises(SystemExit, match=problem):
            guard.main(arguments)
    else:
        guard.main(arguments)
        assert notes.read_text() == "- New\n"


def test_release_guard_reads_the_real_manifest():
    pytest.importorskip("tomllib")
    assert load("ida/release_guard.py").declaredVersions(ROOT)
