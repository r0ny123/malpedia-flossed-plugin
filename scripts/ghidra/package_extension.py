"""Build the ZIP archive that File > Install Extensions in Ghidra accepts.

Adapted from mcrit-plugin (https://github.com/familiary/mcrit-plugin) by r0ny123.
"""

import argparse
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NAME = "MalpediaFLOSSed"
SHIPPED = ("ghidra_scripts", "icons", "malpedia_flossed_plugin", "LICENSE", "README.md")
OTHER_TOOLS = tuple(ROOT / "malpedia_flossed_plugin" / name for name in ("ida", "binja", "ui_qt"))
PROPERTIES = """\
name={name}
description=Looks up strings in Malpedia FLOSSed. Tick "In Tool" for MalpediaFlossed.py in the \
Script Manager, then run Tools > Malpedia FLOSSed.
author=Daniel Plohmann, r0ny123
createdOn=
version={ghidra}
"""


def package(output: Path, ghidra: str) -> list[str]:
    paths = []
    for name in SHIPPED:
        path = ROOT / name
        paths += [path, *sorted(path.rglob("*"))] if path.is_dir() else [path]
    names = [f"{NAME}/"]
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        # Ghidra's installer creates only the folders that have an entry of their own
        archive.writestr(names[0], "")
        for path in paths:
            if path.name == "__pycache__" or path.suffix == ".pyc":
                continue
            if not any(map(path.is_relative_to, OTHER_TOOLS)):
                names.append(f"{NAME}/{path.relative_to(ROOT).as_posix()}")
                archive.write(path, names[-1])
        for name, text in (
            ("extension.properties", PROPERTIES.format(name=NAME, ghidra=ghidra)),
            ("Module.manifest", ""),
        ):
            names.append(f"{NAME}/{name}")
            member = zipfile.ZipInfo(names[-1])
            member.external_attr = 0o100644 << 16
            archive.writestr(member, text)
    return names


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--ghidra", default="12.0", help="version the extension is marked for")
    arguments = parser.parse_args()
    names = package(arguments.output, arguments.ghidra)
    print(f"{len(names)} entries written to {arguments.output}")
