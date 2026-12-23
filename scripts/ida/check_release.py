"""Check that an `ida-v*` tag can be released, write its notes and print the workflow's outputs."""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG = "malpedia_flossed_plugin/ida/config.py"
MANIFEST = "malpedia_flossed_plugin/ida/ida-plugin.json"


def check(tag: str, root: Path = ROOT) -> tuple[str, str]:
    """Return the version and the changelog section of the tag."""
    if not re.fullmatch(r"ida-v\d+\.\d+\.\d+((a|b|rc)\d+)?", tag):
        sys.exit(f"{tag} is not a tag like ida-v1.2.3 or ida-v1.2.3rc1")
    version = tag.removeprefix("ida-v")
    if json.loads((root / MANIFEST).read_text("utf-8"))["plugin"]["version"] != version:
        sys.exit(f"{MANIFEST} has another version than {tag}")
    if f'\nVERSION = "{version}"\n' not in (root / CONFIG).read_text("utf-8"):
        sys.exit(f"{CONFIG} has another version than {tag}")
    for section in (root / "CHANGELOG.md").read_text("utf-8").split("\n## ")[1:]:
        heading, _, notes = section.partition("\n")
        if re.fullmatch(rf"\[{re.escape(version)}\] - \d{{4}}-\d\d-\d\d", heading.strip()):
            notes = re.sub(r"^\[[^]]+\]: \S+$", "", notes, flags=re.MULTILINE).strip()
            if notes:
                return version, notes
    sys.exit(f"CHANGELOG.md has no notes under `## [{version}] - YYYY-MM-DD`")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: check_release.py TAG NOTES_FILE")
    released, text = check(sys.argv[1])
    Path(sys.argv[2]).write_text(f"{text}\n", "utf-8")
    prerelease = "true" if re.search("[a-z]", released) else "false"
    print(f"version={released}\nprerelease={prerelease}")
