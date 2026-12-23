# Security

Please report vulnerabilities privately with
[Report a vulnerability](https://github.com/malpedia/malpedia-flossed-plugin/security/advisories/new),
not in an issue. Only the latest release of each plugin gets fixes.

## What the plugins trust

- **The binary** is untrusted. Its strings are shown as plain text, with control and bidirectional
  characters made visible.
- **The service** is untrusted too. Its answers are limited in size, parsed as JSON and checked
  before use. The plugins never run or save them.
- **The strings of the binary** may be confidential. They leave the computer only for the configured
  service, and after a notice if that is the public one. "Analyze on open" turns the notice off.
- **An `http://` service URL** sends the strings unencrypted. Use it for a service on your own
  computer or network only.
