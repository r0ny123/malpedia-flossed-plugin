# Releasing the Malpedia FLOSSed plugins

This repository follows the release process shared across the MCRIT ecosystem
([smda](https://github.com/danielplohmann/smda), [purepdb](https://github.com/danielplohmann/purepdb),
[mcrit](https://github.com/familiary/mcrit), [mcritweb](https://github.com/fkie-cad/mcritweb),
[mcrit-plugin](https://github.com/familiary/mcrit-plugin),
[docker-mcrit](https://github.com/familiary/docker-mcrit) and this repository,
[malpedia-flossed-plugin](https://github.com/malpedia/malpedia-flossed-plugin)). The shape is the
same everywhere; this file states what is specific to this repository.

| Plugin | Version in | Release | Released by |
| :--- | :--- | :--- | :--- |
| IDA | `malpedia_flossed_plugin/ida/ida-plugin.json` and `ida/config.py` | tag `ida-vX.Y.Z`, never the latest release | pushing the tag |
| Binary Ninja | `plugin.json` | tag `X.Y.Z`, always the latest release | running the workflow |
| Ghidra | none yet | none yet | |

The two plugins are versioned on their own and start at 1.0.0.

## Who approves what

- A maintainer (see [CODEOWNERS](.github/CODEOWNERS)) approves the pull request that raises a
  version. That approval is the approval of the release. There are two code owners, so that each can
  approve the pull requests of the other.
- Only maintainers can push `ida-v*` tags. The Binary Ninja release can be run by everyone with
  write access.

## Versioning

[Semantic Versioning](https://semver.org/spec/v2.0.0.html) over what a user sees: settings, the
minimum version of the tool, and how the plugin is installed.

## Changelog

`CHANGELOG.md` follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). A pull request that
changes something users notice adds its entry under `## [Unreleased]`. Start it with the tool if it
concerns only one. The `Changelog` check fails a pull request that changes shipped files without an
entry; the `no-changelog` label turns it off. Dependency updates need no entry.

## IDA

1. In a pull request, set the version in both files, rename `## [Unreleased]` to
   `## [X.Y.Z] - YYYY-MM-DD`, open an empty `## [Unreleased]` above it, and update the links at the
   end of the file.
2. Check the release, and read the notes it writes:

   ```bash
   python scripts/ida/check_release.py ida-vX.Y.Z notes.md
   ```

3. Once it is merged and CI is green, tag the merge commit:

   ```bash
   git tag -a ida-vX.Y.Z -m "Malpedia FLOSSed for IDA X.Y.Z"
   git push origin ida-vX.Y.Z
   ```

`ida-release.yml` then checks that the tag matches the version, the changelog and `main`, runs CI
on that commit, and publishes the ZIP with the changelog section as its notes. A pre-release is
tagged `ida-vX.Y.Zrc1`, also `a1` or `b1`.

[HCLI](https://hcli.docs.hex-rays.com/) finds the plugin through GitHub, and reads only the ten
newest releases of a repository. If Binary Ninja releases push the newest IDA release out of those,
release the IDA plugin again.

## Binary Ninja

1. In a pull request, raise the version in `plugin.json` and add the changelog entries.
2. Once it is merged and CI is green:

   ```bash
   gh workflow run binja-release.yml -f dry-run=true
   gh workflow run binja-release.yml
   ```

[extensions.binary.ninja](https://extensions.binary.ninja) reads the version in `plugin.json` at the
commit of the latest release, which is why IDA releases never become the latest one.

The first release also needs a request to add the plugin, in
[Vector35/community-plugins](https://github.com/Vector35/community-plugins/issues).

## If a release fails

- Before anything is published: fix the cause on `main`, delete the tag with
  `git push --delete origin ida-vX.Y.Z`, and tag again.
- A draft exists: delete it, then run the failed job again.
- A published release is wrong: release a new version. Never move a published tag.

## Once per repository

- Labels `no-changelog` and `dependencies`.
- A ruleset for `main`: pull requests with an approval of a code owner, and the CI, title and
  changelog checks.
- A tag ruleset for `ida-v*` and `[0-9]*.[0-9]*.[0-9]*`: nobody moves or deletes them. A failed tag
  then needs a maintainer's bypass to be deleted.
- A tag ruleset for `ida-v*` alone: only maintainers create them. The Binary Ninja workflow creates
  its own tags and must not be restricted.
- Immutable releases, under Settings > General > Releases.
- Private vulnerability reporting, under Settings > Security.
