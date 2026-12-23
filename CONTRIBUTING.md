# Contributing

## Setup

```bash
python -m pip install -r requirements-dev.txt
pre-commit install   # optional
ruff check . && ruff format --check . && python -m pytest
```

The tests need none of the tools. They run against a local copy of the service with a small
collection, never against strings.malpedia.io.

The tests in `tests/ghidra_app` run the script in a real Ghidra. They are skipped unless
`GHIDRA_INSTALL_DIR` is set and the PyGhidra of that Ghidra is installed:

```bash
pip install --no-index --find-links "$GHIDRA_INSTALL_DIR/Ghidra/Features/PyGhidra/pypkg/dist" pyghidra
python -m pytest tests/ghidra_app
```

## Layout

| Folder | Contents |
| :--- | :--- |
| `malpedia_flossed_plugin/core` | lookup, scores, filters and settings, with the standard library only |
| `malpedia_flossed_plugin/ui_qt` | the PySide6 panel of IDA and Binary Ninja |
| `malpedia_flossed_plugin/ida`, `binja`, `ghidra` | what each tool needs of its own |
| `ghidra_scripts` | the script that Ghidra shows |
| `scripts` | packaging and the release checks |

`plugin.json` and `__init__.py` in the root belong to Binary Ninja, which loads the repository as it
is.

## Trying a change

- **IDA**: build the ZIP and install it with HCLI, as in the [README](README.md#ida).
- **Binary Ninja**: link your clone into the user plugin folder.
- **Ghidra**: add `ghidra_scripts` of your clone to the Script Manager's script directories.

Try lookups with a small file. A service of your own takes any load; the public one is shared.

Before a release, go through these in every tool that changed: first lookup with the notice, a
second one after changing the service URL, each filter, sorting by every column, jumping to an
address, an unreachable service, and closing the panel and the database during a lookup.

## Pull requests

- The title is a [conventional commit](https://www.conventionalcommits.org/) with one of the scopes
  `core`, `ui`, `ida`, `binja`, `ghidra`, `ci` or `docs`, such as `fix(ida): keep the panel open`.
  It becomes the commit message.
- A change that users notice needs an entry in [CHANGELOG.md](CHANGELOG.md), see
  [RELEASING.md](RELEASING.md#changelog).
- Say which tool and version you tried it in.
