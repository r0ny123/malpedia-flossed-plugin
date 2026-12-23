"""Build the ZIP archive of the IDA plugin.

Adapted from mcrit-plugin (https://github.com/familiary/mcrit-plugin) by r0ny123.
"""

import argparse
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "malpedia_flossed_plugin"
# HCLI requires the manifest and the entry point at the archive root
AT_ROOT = (
    PACKAGE / "ida" / "ida-plugin.json",
    PACKAGE / "ida" / "ida_malpedia_flossed.py",
    ROOT / "LICENSE",
    ROOT / "README.md",
)
OTHER_TOOLS = (PACKAGE / "binja", PACKAGE / "ghidra")


def package(output: Path) -> list[str]:
    files = {path.name: path for path in AT_ROOT}
    for path in sorted(PACKAGE.rglob("*.py")):
        if path not in AT_ROOT and not any(map(path.is_relative_to, OTHER_TOOLS)):
            files[path.relative_to(ROOT).as_posix()] = path
    for path in sorted((ROOT / "icons").iterdir()):
        files[path.relative_to(ROOT).as_posix()] = path
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, path in files.items():
            archive.write(path, name)
    return list(files)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    arguments = parser.parse_args()
    print(f"{len(package(arguments.output))} files written to {arguments.output}")
