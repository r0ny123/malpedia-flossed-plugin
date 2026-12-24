# Changelog

All notable changes to the plugins are documented in this file, in the format of
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/). [RELEASING.md](RELEASING.md) states how
the plugins are versioned and when to add an entry. Release headings carry the IDA plugin's version;
an entry that names IDA, Binary Ninja or Ghidra applies to that plugin only.

## [Unreleased]

The plugin moves here from
[malpedia-flossed](https://github.com/malpedia/malpedia-flossed/tree/2f7cf15/plugins/malpediaflossed).

### Added

- Settings for the service URL, the request timeout and analyzing on open, in the settings of each
  tool. They replace `config.py`.
- A notice before the first lookup that the strings are sent to strings.malpedia.io. It does not
  appear for your own service, or if "Analyze on open" is on.
- A text filter for strings, families and tags. `family:win.zeus`, which a click on a family sets,
  shows the strings of exactly that family. In IDA and Binary Ninja, typing in the table sets it too.
- Rate limits, timeouts, refused requests and unexpected answers of the service are shown instead of
  raising an exception. Rate limits of up to 10 seconds are waited out.
- A toolbar, icons, and menu entries for the panel and its settings in every tool. Ctrl-Shift-Y opens
  the plugin in IDA and Ghidra.
- IDA: UTF-16 strings are looked up too. Your own settings of the Strings window stay as they are.
- Binary Ninja: strings that Binary Ninja derives, such as stack strings, are looked up too.
- Ghidra: an extension ZIP for File > Install Extensions, and the filters as tool options.

### Changed

- The lookup runs in the background, and no longer needs the `requests` package. The strings of
  larger files go out in up to six requests at a time, compressed answers are accepted, and a lookup
  can be cancelled.
- The family overview and the details of a string appear in the panel instead of the console.
- "Show invalid strings" shows them whatever the minimum score is.
- IDA: needs 9.2 or newer, and installs with HCLI.
- Binary Ninja: needs 6.0 or newer. The panel is a sidebar instead of a dock.
- Ghidra: a script for Ghidra 12 in PyGhidra mode replaces the Ghidrathon one. It shows the strings in
  a table and prints the family overview to the console.

### Removed

- Reading `malpedia_flossed.json` directly. For offline use, run the service yourself with
  `compose.yaml` of malpedia-flossed and set its address in the settings.
- Cutter support, which was unfinished.

### Fixed

- Changing a filter before the first analysis, and an empty string, no longer raise an exception.

[Unreleased]: https://github.com/malpedia/malpedia-flossed-plugin/commits/main
