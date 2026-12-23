import importlib.util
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


@pytest.fixture
def release(tmp_path):
    folder = tmp_path / "malpedia_flossed_plugin" / "ida"
    folder.mkdir(parents=True)
    (folder / "ida-plugin.json").write_text('{"plugin": {"version": "1.2.3"}}')
    (folder / "config.py").write_text('import json\n\nVERSION = "1.2.3"\n')
    (tmp_path / "CHANGELOG.md").write_text(
        "# Changelog\n\n## [Unreleased]\n\n## [1.2.3] - 2027-01-01\n\n### Added\n\n- New\n\n"
        "## [1.2.2] - 2026-12-31\n\n- Old\n\n[1.2.3]: https://example.com\n"
    )
    return tmp_path


def test_release_notes(release):
    check = load("ida/check_release.py").check
    assert check("ida-v1.2.3", release) == ("1.2.3", "### Added\n\n- New")


@pytest.mark.parametrize("tag", ["v1.2.3", "ida-v1.2", "ida-v1.2.3-1", "ida-v1.2.3\n"])
def test_release_needs_a_valid_tag(release, tag):
    with pytest.raises(SystemExit, match="is not a tag"):
        load("ida/check_release.py").check(tag, release)


@pytest.mark.parametrize(
    ("name", "old", "new"),
    [
        ("malpedia_flossed_plugin/ida/ida-plugin.json", "1.2.3", "1.2.4"),
        ("malpedia_flossed_plugin/ida/config.py", "1.2.3", "1.2.4"),
        ("CHANGELOG.md", "[1.2.3] -", "[1.2.4] -"),
        ("CHANGELOG.md", "### Added\n\n- New\n", ""),
    ],
)
def test_release_needs_matching_files(release, name, old, new):
    path = release / name
    path.write_text(path.read_text().replace(old, new))
    with pytest.raises(SystemExit, match=name):
        load("ida/check_release.py").check("ida-v1.2.3", release)
