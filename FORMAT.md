# Formats

This page describes what the store reads from a release, what it checks, and what it publishes for Silverdash.

## The release

The store reads a repository's **latest release**, as GitHub names it: drafts and pre-releases are skipped. The
release has these assets:

| Asset | |
|---|---|
| `silverdash-app.json` | The manifest, described below. Required. |
| The package | A zip, named by the manifest's `package`. Required. |
| The icon | A PNG, named by the manifest's `icon`. Optional. |
| Screenshots | PNG or JPEG files, named by the manifest's `screenshots`. Optional. |

Assets are named by file name, not URL, so everything an app lists comes from its own release.

## The manifest: `silverdash-app.json`

```json
{
  "schema": 1,
  "name": "Starfall",
  "version": "1.2.0",
  "category": "games",
  "format": "plugin",
  "package": "Starfall-1.2.0.zip",
  "summary": "Catch the falling stars before they reach the ground.",
  "description": "A longer description, shown on the app's page.\n\nLine breaks are kept.",
  "icon": "icon.png",
  "screenshots": ["screenshot-1.png", "screenshot-2.png"],
  "minSilverdash": "1.0",
  "license": "MIT",
  "homepage": "https://example.com/starfall",
  "maintainers": ["someone", "a-friend"]
}
```

| Field | Required | |
|---|---|---|
| `schema` | yes | `1`. |
| `name` | yes | Up to 40 characters. |
| `version` | yes | Up to 32 characters, shown as it is. Updates are found by release, not by comparing versions. |
| `category` | yes | `apps`, `games`, `plugins` or `shells`. |
| `format` | yes | `xex`, `plugin` or `shell`; which ones a category takes is in the next table. |
| `package` | yes | The zip's asset name. |
| `summary` | yes | One line, up to 80 characters. |
| `description` | no | Up to 4000 characters. |
| `icon` | no | A square PNG asset, 64 to 512 pixels on a side, up to 1 MB. |
| `screenshots` | no | Up to 6 PNG or JPEG assets, up to 2 MB each. |
| `minSilverdash` | no | The lowest Silverdash version the app runs on, such as `1.0`. |
| `license` | no | An SPDX licence id, such as `MIT`. |
| `homepage` | no | An `https://` address. |
| `needs` | no | What the player supplies, in up to 80 characters, such as `Your own copy of the game's data`. |
| `launch` | no | An `xex` app's executable, at the package's root: `default.xex` unless it says otherwise. |
| `maintainers` | no | Up to 10 GitHub accounts that may register the app or take it off the store, besides the repository's owner and whoever published its latest release. An organisation's repository whose releases its workflow publishes names its people here. |

| Category | Formats |
|---|---|
| `apps` | `xex` or `plugin` |
| `games` | `xex` or `plugin` |
| `plugins` | `plugin` |
| `shells` | `shell` |

Other fields are ignored, so later schemas can add some.

## The package

The zip holds the files at its root, or inside one folder at its root (as zipping a folder makes). Every name must
suit the console's drives: up to 42 characters, without `\ / : * ? " < > |`, and no `..` or absolute paths. The
package is up to 1 GB unpacked.

**`xex`**: an app that runs on its own, such as one built with the Xbox 360 Homebrew App Development Kit.

```
default.xex         or the manifest's "launch"
...                 everything else the app needs, as it runs from its folder
```

Silverdash installs it in a folder of its own under `Apps`. The store chooses the folder's name from the repository's
name, and keeps it for good: an app a catalogue listed before keeps the catalogue's folder.

**`plugin`**: a Silverdash plugin ([PLUGINS.md](https://github.com/Digiex/Silverdash360/blob/avalonia-port/PLUGINS.md)).

```
plugin.json
plugin.dll
Assets\...          optional
```

Silverdash installs it as `Plugins\<id>\`. `plugin.json` must have:
- `id`: 1 to 40 characters, lower-case letters, digits, `.`, `_` and `-`, starting with a letter or digit;
- `version`, equal to the manifest's;
- `api`, a whole number;
- `assembly`, the plugin's assembly name. Silverdash makes it optional, but the store needs it, because two plugins
  with the same assembly name can't run together.

**`shell`**: a Silverdash dashboard shell.

```
<id>.dll
```

One assembly and nothing else. Silverdash installs it as `Shells\<id>.dll`. The id follows the plugin id's rules.

### Names are first come, first served

Plugin ids, plugin assembly names and shell ids are shared by everything installed on a console, so each belongs to
the first app listed with it. An app whose release takes one listed by another is refused until it changes it.
Assembly names starting with `System`, `Microsoft`, `Avalonia`, `Adk360`, `Silverdash360`, `SkiaSharp` or
`HarfBuzzSharp`, and shell or plugin ids Silverdash uses itself, are taken already.

## What the store publishes: `index.json`

Silverdash reads `https://<store>/index.json`. An app appears in it once its release has passed every check. When a
later release fails one, the app keeps its last good release in the index, and `status.json` says what failed.

```json
{
  "schema": 1,
  "generated": "2026-12-13T10:00:00Z",
  "apps": [
    {
      "id": "someone/starfall",
      "repoId": 123456789,
      "name": "Starfall",
      "version": "1.2.0",
      "category": "games",
      "format": "plugin",
      "summary": "Catch the falling stars before they reach the ground.",
      "description": "...",
      "author": "someone",
      "source": "https://github.com/someone/starfall",
      "release": 987654321,
      "releaseUrl": "https://github.com/someone/starfall/releases/tag/v1.2.0",
      "published": "2026-12-12T18:00:00Z",
      "install": "Plugins/starfall",
      "pluginId": "starfall",
      "assembly": "Someone.Starfall",
      "package": {
        "url": "https://github.com/someone/starfall/releases/download/v1.2.0/Starfall-1.2.0.zip",
        "size": 1048576,
        "unpacked": 2097152,
        "sha256": "..."
      },
      "attested": true,
      "icon": "https://github.com/someone/starfall/releases/download/v1.2.0/icon.png",
      "screenshots": ["https://..."],
      "minSilverdash": "1.0",
      "license": "MIT",
      "homepage": "https://example.com/starfall"
    }
  ]
}
```

- **`id`** is the repository's `owner/name`, and `repoId` GitHub's number for it, which stays the same when the
  repository is renamed or moves. Silverdash keys what it installed by `repoId`.
- **`release`** is the release's number, for an app listed from its own releases.
- **An update** is a different `package.sha256`: Silverdash compares that, as it is there for every app.
- **`install`** is where it goes, from the folder Silverdash runs from: `Apps/<folder>`, `Plugins/<id>` or
  `Shells/<id>.dll`.
- **`package.archive`** is `"7z"` for a package that is a 7-Zip archive (from a feed, below). Without it, the package
  is a zip. A 7z package follows the zip's rules: its files at its root or in one folder there, names that suit the
  console. The store accepts only the 7z coders it can check, all of which SharpCompress, the reader Silverdash is to
  use for these packages, decodes:
  Copy, LZMA, LZMA2, Delta, the branch filters (x86, PowerPC, IA-64, ARM, ARM Thumb, SPARC), BZip2 and Deflate. It
  refuses the others, including BCJ2, PPMd and encryption. A Silverdash that doesn't know `archive` can't install
  these apps.
- **`package.sha256`** is the package's hash, taken by the store when it checked the package. Silverdash refuses a download
  whose hash differs.
- **`attested`** is true when the zip has a GitHub build provenance attestation from the app's own repository
  ([`actions/attest-build-provenance`](https://github.com/actions/attest-build-provenance)): it was built by that
  repository's workflow.
- **`launch`** (the `xex` format) is the executable to start in the app's folder.
- **`via`** is there for an app listed from a catalogue or a feed (below): its `id`, `name` and `url`. Silverdash shows
  `name` as where the app came from.
- `pluginId` and `assembly` (the plugin format) or `shellId` (shells) are there for those formats only, as are the
  optional fields the manifest gave.

`status.json` has an entry for every registered repository and every catalogue and feed entry: whether it is listed,
the release it was last checked at, and the problems found, if any. Its `catalogues` say how each catalogue and feed
last read.

## Catalogues

The store also lists the apps of the catalogues `sources.json` names. Today that's xenosworks's
[Homebrew App Catalogue](https://github.com/xenosworks/homebrew-app-catalogue), whose entries are added by pull
request there. Its `catalogue.json` gives each app's source repository, its package's address, size and SHA-256, and the
executable to start. From each entry the store makes an `xex` app:

| Store | From the catalogue |
|---|---|
| `id`, `repoId` | the GitHub repository its `source` names |
| `category` | `sources.json`'s map of the catalogue's categories: `ports` are `games`, `emulators` and `tools` are `apps` |
| `summary` | its `sentence`, cut at a word to 80 characters; the whole sentence goes in `description` |
| `description` | the sentence when cut, and `changes` as "What's new" |
| `install` | `Apps/<its id>`, the folder the catalogue's own store installs it in |
| `launch`, `needs`, `license`, `version`, `author` | its own |
| `screenshots` | its `screenshot`, from where the catalogue is served |

Each package is downloaded and checked as a registered app's is, and must be the size and SHA-256 the catalogue
gives. A catalogue with a lower `serial` than the last one read is refused, so an old copy can't bring back older
versions. When a catalogue can't be read, its last good copy stays.

The catalogue's apps are keyed by their repository, as registered apps are, so their developers decide:
- **A developer who registers the repository** ("Add my app") replaces the catalogue's listing with their own, which
  updates itself from then on. It keeps the catalogue's `Apps` folder, so a console that installed it from the
  catalogue sees the new release as an update.
- **A developer who asks for it to be taken off** ("Remove my app") takes the catalogue's listing off too, and it
  stays off, whatever the catalogue lists, unless they register it again. `apps.json`'s `optedOut` keeps the list.

## Feeds: ConsoleMods.org

The store also lists the apps of the INI feeds `sources.json` names under `feeds`. Today that's
[ConsoleMods.org](https://consolemods.org/wiki/Xbox_360:Homebrew_Store)'s lists, which **Derf**'s **Xbox 360 Homebrew
Store** (an Aurora script) installs from. Derf agreed to the store reading them. The store lists them with `via` named
"ConsoleMods.org (Derf's Xbox 360 Homebrew Store)". ConsoleMods.org's CloudFlare challenges automated requests that
don't say "Aurora" in their User-Agent, so this source's requests send the source's `userAgent`. GitHub API requests
never send it.

The feed's main file (`ConsoleModsRepo.ini`) names its lists, each with a `type` that says where Aurora installs it.
The store takes the lists whose `type` puts each app in a folder of its own, and maps them to its categories with
`sources.json`'s `types`:

| `type` | Category | |
|---|---|---|
| `App` | `apps` | the Apps and Dashboards lists |
| `Emulator` | `apps` | |
| `Homebrew`, `Game` | `games` | |
| `PublicProfile`, `Profile` | not taken | console content (STFS packages) for profiles' content folders |
| `Other` | not taken | files for paths of their own: USB drives, Aurora scripts, DashLaunch plugins |

A list is an INI file of sections, one an app: `itemTitle`, optional `itemVersion`, `itemAuthor` and
`itemDescription`, `dataurl` (the package) and `path` (its folder). From each section the store makes an `xex` app:

| Store | From the feed |
|---|---|
| `id`, `repoId` | see "Keys", below |
| `name`, `version`, `author` | `itemTitle`, `itemVersion` (`-` when there's none), `itemAuthor` |
| `summary` | `itemDescription`, cut at a word to 80 characters; the whole goes in `description` |
| `needs` | "Your own copy of the game's files", when the description says it requires purchased game files |
| `install` | `Apps/<path>` |
| `launch` | found in the package: `default.xex` at its root, or else its root's only `.xex`, or else the root `.xex` named as `path` is |
| `package` | `dataurl`, with the size and SHA-256 the store measured when it downloaded it, and `"archive": "7z"` |
| `source` | the GitHub repository, or a `Source: https://...` the description names, or the feed's page |

Each package is downloaded and decoded, every file's CRC checked, and the app checked as an `xex` package is. The
store refuses, and `status.json` says why:
- a package in several parts (`dataurlpart2`...), or not a 7z archive, or not a file on the feed's own host;
- a `path` that isn't one folder name: a drive (`Hdd1:\`), or folders inside folders (`Copy to USB Drive\...`);
- a package with no executable at its root, or several and none chosen by the rule above;
- what `sources.json`'s `exclude` names: Microsoft's own retail dashboards.

The store downloads at most 30 new packages a run, so the first runs fill the list gradually. A package is asked about
again (with its ETag) when its list changes, and once a day. When a list or a package can't be had, the last good
listing stays.

### Keys

- **An app whose description names its GitHub repository** (`Source: https://github.com/owner/name`) is keyed by that
  repository, as a catalogue's app is. Its developer decides: registering the repository replaces the feed's listing
  with their own, in the same `Apps` folder, and "Remove my app" takes the feed's listing off too (`optedOut`).
- **Any other app** is keyed by its place in the feed. Its `id` is `<host>/<list>/<section>`, such as
  `consolemods.org/games/360sweeper`. A section's name is unique within its list, by the feed's own rules. Its `repoId`
  is a negative number made from that `id` (the first 6 bytes of its SHA-256, negated), so it can never be a GitHub
  repository's, and it stays the same while the section keeps its name. Silverdash must read `repoId` as a signed
  64-bit number. A section the feed renames is a new app.
  These apps have no developer the store can check, so it is the store's owner who takes one off: `blocklist.json`'s
  `repos` takes its `id`.
