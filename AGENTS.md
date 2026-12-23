# AGENTS.md

Plugins for IDA, Binary Ninja and Ghidra that look up strings in Malpedia FLOSSed. Read
[CONTRIBUTING.md](CONTRIBUTING.md) for the layout and checks, and [RELEASING.md](RELEASING.md)
before touching versions, the changelog or the release workflows.

- `core` imports nothing but the standard library, and `ui_qt` nothing of a tool.
- PySide6 only. Supported: IDA 9.2, Binary Ninja 6.0 (build 10601), Ghidra 12.0 in PyGhidra mode, and
  Python 3.10.
- A setting is declared in `core/config.py` and in `ida/ida-plugin.json`; a test compares them.
- Read IDA's database on the main thread and Binary Ninja's strings on a worker. Never wait for the
  network on a UI thread.
- After changing IDA's string list options, restore them and rebuild the list. IDA crashes if an open
  Strings window finds it cleared.
- Treat strings and service answers as untrusted: plain text in the UI, checked types.
- Never send real samples' strings to strings.malpedia.io in a test.
