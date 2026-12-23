# Malpedia FLOSSed

Plugins for IDA, Binary Ninja and Ghidra that look up the strings of a binary in
[Malpedia FLOSSed](https://github.com/malpedia/malpedia-flossed), a collection of 5.6 million
strings from more than 2,000 malware families.

- See which families share a string, how rare it is and how it is tagged
- Rank the families by the strings they share with the binary
- Jump from a string to its address, and hide potential trash strings and duplicates

![Malpedia FLOSSed in IDA](docs/images/ida.png)

## Privacy

The plugins send the strings of the binary, and nothing else, to
[strings.malpedia.io](https://strings.malpedia.io). They ask before they do so. To keep
the strings to yourself, [run your own service](#your-own-service).

## IDA

Needs IDA 9.2 or newer and [HCLI](https://hcli.docs.hex-rays.com/).

```bash
hcli plugin install malpedia-flossed
```

Until the first release, install it from a clone of this repository:

```bash
python scripts/ida/package_plugin.py dist/malpedia-flossed-ida.zip
hcli plugin install dist/malpedia-flossed-ida.zip
```

Open the panel with View > Open subviews > Malpedia FLOSSed or Ctrl-Shift-Y.

## Binary Ninja

Needs Binary Ninja 6.0 (build 10601) or newer. Clone this repository into the folder that
Plugins > Open Plugin Folder... opens, and restart Binary Ninja.

Open the panel with its icon in the sidebar or with Plugins > Malpedia FLOSSed > Show Panel.

![Malpedia FLOSSed in Binary Ninja](docs/images/binja.png)

## Ghidra

Needs Ghidra 12.0 or newer, started with `support/pyghidraRun`.

1. Build the extension: `python scripts/ghidra/package_extension.py dist/malpedia-flossed-ghidra.zip`,
   with `--ghidra` and your version to avoid Ghidra's warning about another one.
2. In the project window, add the ZIP with File > Install Extensions and restart Ghidra.
3. In the CodeBrowser, open Window > Script Manager and tick "In Tool" for `MalpediaFlossed.py`.

Instead of steps 1 and 2 you can add `ghidra_scripts` of a clone to the Script Manager's script
directories. Keep the clone complete, since the script needs the files next to that folder.

Run it with Tools > Malpedia FLOSSed, its toolbar button or Ctrl-Shift-Y. The family ranking is
printed to the console.

![Malpedia FLOSSed in Ghidra](docs/images/ghidra.png)

## Scores

A string that the collection does not contain scores 100. Every other score is
`2000 / (families + 20)`, so a string of one family scores 95 and one of 200 families scores 9.
Strings that score below 50 are hidden at first.

Potential trash strings are those with many characters that are rare in readable text. Strings with
characters outside of ASCII, unprintable ones or more than 131,072 characters cannot be looked up
and count as invalid.

## Settings

| Setting | Default |
| :--- | :--- |
| Service URL | `https://strings.malpedia.io/api/query` |
| Request timeout (seconds) | `30` |
| Analyze on open | off; sends the strings without asking first |

They are under Edit > Plugins > Malpedia FLOSSed settings... in IDA, Settings > Malpedia FLOSSed in
Binary Ninja, and Edit > Tool Options > Malpedia FLOSSed in Ghidra. Ghidra's filters are there too.

## Your own service

[malpedia-flossed](https://github.com/malpedia/malpedia-flossed) contains the service and its data.
Unpack the newest archive in its `data` folder to `data/malpedia_flossed.json`, start the service
with `docker compose up`, and set the service URL to `http://localhost/api/query`.

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md), [RELEASING.md](RELEASING.md) and [CHANGELOG.md](CHANGELOG.md).

## Credits

- Daniel Plohmann ([@danielplohmann](https://github.com/danielplohmann)): Malpedia FLOSSed and the
  original plugin
- Rony ([@r0ny123](https://github.com/r0ny123)): the plugins in this repository. Their structure,
  packaging and release process come from
  [mcrit-plugin](https://github.com/familiary/mcrit-plugin), and files adapted from it say so.
- [Lucide](https://lucide.dev): toolbar icons, see [icons/NOTICE.md](icons/NOTICE.md)

The code is under the [MIT license](LICENSE). The data that the service returns is under
[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
