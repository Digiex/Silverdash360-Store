# Formats

This page describes what the store reads from a release, what it checks, and what it publishes for Silverdash.

## The release

The store reads a repository's **latest release**, as GitHub names it: drafts and pre-releases are skipped. The
release has these assets:

| Asset | |
|---|---|
| `silverdash-app.json` | The manifest, described below. Required. It can be named `app-manifest.json` instead. |
| The package | A zip, or an `xex` or `exe` app's executable itself, named by the manifest's `package`. Required. |
| The icon | A PNG, named by the manifest's `icon`. Optional. |
| Screenshots | PNG or JPEG files, named by the manifest's `screenshots`. Optional. |

Assets are named by file name, not URL, so everything an app lists comes from its own release.

**The manifest's name.** A project that would rather its release didn't name this store can call the manifest
`app-manifest.json`; it is the same file. The store ignores fields it doesn't know, so a project can keep fields of
its own in it, for an updater of its own, say. A release that has both names is read from `silverdash-app.json`.

## The manifest: `silverdash-app.json`

```json
{
  "schema": 1,
  "name": "Starfall",
  "version": "1.2.0",
  "category": "games",
  "format": "plugin",
  "platform": "managed",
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
| `category` | yes | `apps`, `games`, `plugins`, `shells` or `dashlaunch`. |
| `format` | yes | `xex`, `exe`, `plugin`, `shell` or `dashlaunch`; which ones a category takes is in the next table. |
| `platform` | no | What it runs on: `xbox360`, `windows` or `managed` (both); which ones a format takes, and what it is when the manifest doesn't say, is in the table after next. |
| `package` | yes | The package's asset name: a `.zip`, or for an `xex` or `exe` app or a DashLaunch plugin that is one file, the `.xex` or `.exe` itself. |
| `summary` | yes | One line, up to 80 characters. |
| `description` | no | Up to 4000 characters. |
| `icon` | no | A square PNG asset, 64 to 512 pixels on a side, up to 1 MB. |
| `screenshots` | no | Up to 6 PNG or JPEG assets, up to 2 MB each. |
| `minSilverdash` | no | The lowest Silverdash version the app runs on, such as `1.0`. The store raises it to `1.1` for an `exe`, a DashLaunch plugin, and a package that is the executable itself: earlier versions can't install those, and don't list what needs a later version. |
| `maxSilverdash` | no | The highest Silverdash version that lists the app, such as `1.1.0`: a later one hides it. For what only an older version needs, such as a fix for it. `1.1` and `1.1.0` are the same version; it can't be below the lowest version that lists the app. Silverdash360 1.1.0 and older don't read it, and list the app whatever it says. |
| `license` | no | An SPDX licence id, such as `MIT`. |
| `homepage` | no | An `https://` address. |
| `needs` | no | What the player supplies, in up to 80 characters, such as `Your own copy of the game's data`. |
| `launch` | no | An `xex` or `exe` app's executable, at the package's root. An `xex` zip's is `default.xex` unless it says otherwise; an `exe` zip has to say. A DashLaunch plugin's zip names the plugin's `.xex` with it. A package that is the executable itself needs none. |
| `dashlaunchPlugin` | no | For an `xex` app in a zip that comes with a DashLaunch plugin: the plugin's `.xex`, at the package's root. Silverdash offers to have DashLaunch load it. |
| `maintainers` | no | Up to 10 GitHub accounts that may register the app or take it off the store, besides the repository's owner and whoever published its latest release. An organisation's repository whose releases its workflow publishes names its people here. |

| Category | Formats |
|---|---|
| `apps` | `xex`, `exe` or `plugin` |
| `games` | `xex`, `exe` or `plugin` |
| `plugins` | `plugin` |
| `shells` | `shell` |
| `dashlaunch` | `dashlaunch` |

| Format | Platforms | Without `platform` |
|---|---|---|
| `xex` | `xbox360` | `xbox360` |
| `exe` | `windows` | `windows` |
| `dashlaunch` | `xbox360` | `xbox360` |
| `plugin` | `managed`, `xbox360` or `windows` | `managed` |
| `shell` | `managed`, `xbox360` or `windows` | `managed` |

A plugin or a shell is .NET code, which Silverdash360 loads on the console and on a Windows PC alike: that's
`managed`. One that calls what only the console has (its kernel, XAM) is `xbox360`, and one that calls what only a PC
has (Windows, Steam) is `windows`. Silverdash360 lists only what runs where it runs: on the console `xbox360` and
`managed`, on a PC `windows` and `managed`. Silverdash360 versions from before `platform` list every entry, so an
`xbox360` or `windows` plugin should also give the `minSilverdash` of the first version that reads it.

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

**`exe`**: a program for a Windows PC, which Silverdash360 for Windows installs and starts the same way. Its files'
names needn't suit the console's drives; the name of its `launch`, or of a package that is the `.exe` itself, still
does.

```
Game.exe            the manifest's "launch"
...                 everything else it needs, as it runs from its folder
```

**The executable itself.** An `xex` or `exe` app that is one file needs no zip: the manifest's `package` names the
`.xex` or `.exe` asset. The store checks that it is what its name says (an Xbox 360 executable starts with `XEX2`, a
Windows one with `MZ`) and that the name suits the console's drives. Silverdash saves it under that name, alone in the
app's folder, and starts it: `launch` is the package's name.

```json
{"schema": 1, "name": "Tube", "version": "0.4.6", "category": "apps", "format": "xex",
 "package": "tube360.xex", "summary": "Watch videos on the console."}
```

Silverdash360 1.0 unzips every package, so it can't install these or an `exe`. The store gives their entries a
`minSilverdash` of at least `1.1`, and a Silverdash360 doesn't list what needs a later version than it is.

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

**`dashlaunch`**: a plugin for [DashLaunch](https://github.com/cOzInABox/dashLaunch), the console's launcher: a
`.xex` that DashLaunch loads as the console starts, and that stays loaded under every game and dashboard. It is not a
Silverdash plugin (the `plugin` format), and has a category of its own, `dashlaunch`.

```
Plugin.xex          the manifest's "launch"; or the package is this file itself
...                 what the plugin reads from its folder, such as its settings file
```

Silverdash asks before it installs one. It goes in a folder of its own under `DashLaunch` on the console's hard drive,
and its path into a free plugin slot of DashLaunch's `launch.ini` (`plugin1` to `plugin5`), so it loads from the
console's next start. Removing it empties the slot. DashLaunch has five slots: with none free, Silverdash installs
nothing and says so. An update keeps the slot the plugin has and takes no new one, so a plugin taken out of
`launch.ini` by hand stays out.

A listed repository's releases don't change between `dashlaunch` and another format: such a release isn't listed, and
the one before it stays. A plugin made from what was an app is published from a repository of its own.

DashLaunch reads only letters, digits, spaces and `. _ - ( ) $` in a path, so the plugin's file name can have no
other character. An app that comes with a plugin is an `xex` app that names it in `dashlaunchPlugin`, below.

Like an `exe`, it gets a `minSilverdash` of at least `1.1`: Silverdash360 1.0 would unzip it into `Apps` as an app.

**An app with a DashLaunch plugin of its own.** An `xex` app whose zip also holds a DashLaunch plugin names it:

```json
"format": "xex",
"launch": "default.xex",
"dashlaunchPlugin": "Xtune360.xex"
```

The plugin's `.xex` is at the package's root, beside the app's, under a name of letters, digits, spaces and
`. _ - ( ) $`. Silverdash installs the app as any other, then asks whether to have DashLaunch load the plugin, and on
yes writes its path into a free plugin slot of `launch.ini`; removing the app empties the slot. The plugin is not
listed as something to start. DashLaunch is told the file by its drive, so the app has to be on the hard drive, the
first USB drive or a memory unit for the plugin to be loaded: on another drive the app is installed without it. A
plugin the player already put in `launch.ini` by hand, under the same file name, is left as it is. The entry gets a
`minSilverdash` of at least `1.1`. Only a zip can name one, and only the `xex` format.

### Names are first come, first served

Plugin ids, plugin assembly names and shell ids are shared by everything installed on a console, so each belongs to
the first app listed with it. An app whose release takes one listed by another is refused until it changes it.
Assembly names and shell ids starting with `System`, `Microsoft`, `Avalonia`, `Adk360`, `Silverdash360`, `SkiaSharp`,
`HarfBuzzSharp`, `MicroCom`, `SharpCompress` or `adkmedia`, and shell or plugin ids Silverdash uses itself, are taken already.

## What the store publishes: `index.json`

Silverdash reads `https://<store>/index.json`. An app appears in it once its release has passed every check. When a
later release fails one, the app keeps its last good release in the index, and `status.json` says what failed.

```json
{
  "schema": 1,
  "generated": "2026-12-13T10:00:00Z",
  "sections": [
    {"id": "consolemods", "name": "ConsoleMods.org Homebrew Store",
     "credit": "Derf's Xbox 360 Homebrew Store, from ConsoleMods.org's wiki",
     "url": "https://consolemods.org/wiki/Xbox_360:Homebrew_Store"}
  ],
  "apps": [
    {
      "id": "someone/starfall",
      "repoId": 123456789,
      "name": "Starfall",
      "version": "1.2.0",
      "category": "games",
      "format": "plugin",
      "platform": "managed",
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
- **An update** is a different `package.sha256`: Silverdash compares that. A feed's item (the `files` format, below)
  has no hash: for it, an update is a different `version` or package `url`.
- **`platform`** is what it runs on, in every entry: the manifest's, or its format's when the manifest doesn't say.
  Catalogues' and feeds' items are `xbox360`. Silverdash360 reads an entry without one, from an index or a
  `silverdash-store.json` written before it was there, by its format: `xex` and `files` are `xbox360`, `exe` is
  `windows`, `plugin` and `shell` are `managed`.
- **`maxSilverdash`** is there when the manifest gave one: a Silverdash360 of a later version doesn't list the entry, as
  one of an earlier version than `minSilverdash` doesn't. An app it has installed stays installed, and is no longer
  offered updates.
- **`install`** is where it goes. `Apps/<folder>` is a folder on the drive the player picks: an app goes in that
  drive's `Apps\<folder>` and a game (`category` `games`) in its `Games\<folder>`, where Silverdash lists them.
  `DashLaunch/<folder>` is the hard drive's `DashLaunch\<folder>`, for a DashLaunch plugin: a folder's name is one
  item's, under `Apps` and `DashLaunch` alike.
  `Plugins/<id>` and `Shells/<id>.dll` are in the folder Silverdash runs from.
- **`package.sha256`** is the package's hash, taken by the store when it checked the package. Silverdash refuses a download
  whose hash differs.
- **`attested`** is true when the zip has a GitHub build provenance attestation from the app's own repository
  ([`actions/attest-build-provenance`](https://github.com/actions/attest-build-provenance)): it was built by that
  repository's workflow.
- **`dashlaunchPlugin`** (an `xex` app that has one) is the DashLaunch plugin's `.xex` in the app's folder.
- **`launch`** (the `xex` and `exe` formats) is the executable to start in the app's folder; for the `dashlaunch`
  format, the plugin's `.xex` in its folder, which Silverdash names in DashLaunch's `launch.ini`.
- **`package.file`** is there when the package isn't an archive but the app's one file, its executable: the name
  Silverdash saves it under in the app's folder, the same as `launch`. `package.size` and `package.unpacked` are
  then both the file's size. Such an entry, and every `exe`, has a `minSilverdash` of `1.1` or more.
- **`via`** is there for an app listed from a catalogue or a feed (below): its `id`, `name` and `url`. Silverdash shows
  `name` as where the app came from.
- **`section`** is there for an app of a source listed apart from the store's own apps: the `id` of one of the
  index's `sections`, each with its `name`, `credit` and `url`. Silverdash shows a section as a category of its own,
  with the section's apps and games in it, and the web page gives it a heading of its own after the store's
  categories. Today ConsoleMods.org's items are the one section, "ConsoleMods.org Homebrew Store". A source gets a
  section with `section` in `sources.json`.
- `pluginId` and `assembly` (the plugin format) or `shellId` (shells) are there for those formats only, as are the
  optional fields the manifest gave.

**What Silverdash keeps.** When it installs or updates an app, Silverdash saves the app's entry from the index, as it
was, in the app's folder as `silverdash-store.json`, with `installed`, the time, added. That's how it knows the version
installed on any drive, and compares it with the index for updates. It finds an app it installed by `repoId`, then
`id`. An update's files replace the old ones and leave the rest of the folder (an emulator's saves, say) as it is.

`status.json` has an entry for every registered repository and every catalogue and feed entry: whether it is listed,
the release it was last checked at, and the problems found, if any. Its `catalogues` say how each catalogue and feed
last read.

## Catalogues

The store also lists the apps of the catalogues `sources.json` names. Today that's xenosworks's
[Homebrew App Catalogue](https://github.com/xenosworks/homebrew-app-catalogue), whose entries are added by pull
request there. Its `catalogue.json` gives each app's source repository, its package's address, size and SHA-256, and the
executable to start. From each entry the store makes an `xex` app, `platform` `xbox360`:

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

The store also lists the items of the INI feeds `sources.json` names under `feeds`. Today that's
[ConsoleMods.org](https://consolemods.org/wiki/Xbox_360:Homebrew_Store)'s lists, which **Derf**'s **Xbox 360 Homebrew
Store** (an Aurora script) installs from. Derf agreed to the store reading them. The store lists them with `via` named
"ConsoleMods.org (Derf's Xbox 360 Homebrew Store)". ConsoleMods.org's CloudFlare challenges automated requests that
don't say "Aurora" in their User-Agent, so this source's requests send the source's `userAgent`. GitHub API requests
never send it.

**The store lists the feed's items as the feed gives them, without downloading their packages.** It reads only the
lists, through their ETags. So it checks nothing inside a package, and knows no hash, size or executable: Silverdash
installs these items as Aurora's script does, and the store's rules for developers' own releases (no Microsoft
software, the console's name limits, first come for folders) aren't applied to them. The store doesn't host them.

The feed's main file (`ConsoleModsRepo.ini`) names its lists, each with a `type` that says where Aurora installs its
items. `sources.json`'s `types` maps each to a category:

| `type` | Category | Where Aurora puts an item's files |
|---|---|---|
| `App`, `Emulator` | `apps` | the Applications or Emulators folder, or `\Apps\`, `\Emulators\`, then `path` |
| `Homebrew`, `Game` | `games` | the Homebrew folder or `\Homebrew\`; `\Games\`; then `path` |
| `PublicProfile` | `apps` | `\Content\0000000000000000\` then `path`: packages the console's own dashboard shows |
| `Profile` | `apps` | `\Content\<the signed-in profile>\` then `path` |
| `Other` | `apps` | `path` itself, a full path such as `Usb0:\Plugins\` or `Game:\...` |

A list is an INI file of sections, one an item: `itemTitle`, and optionally `itemVersion`, `itemAuthor`, `itemSize`
and `itemDescription`; `dataurl` and `path`, and optionally `dataurlpart2`, `part2path` and so on. A section's name is
unique within its list.

### The `files` format

Each item becomes an entry of the format `files`:

```json
{
  "id": "consolemods.org/games/360sweeper",
  "repoId": -123456789012345,
  "name": "360sweeper",
  "version": "1.0.1",
  "category": "games",
  "format": "files",
  "platform": "xbox360",
  "summary": "An open-source port of Minesweeper.",
  "author": "Wojtan",
  "source": "https://consolemods.org/wiki/Xbox_360:Homebrew_Store",
  "target": {"type": "Homebrew", "path": "360sweeper\\"},
  "install": "Apps/360sweeper",
  "package": {"url": "https://consolemods.org/wiki/images/0/04/360sweeperv1.0.1.7z", "path": "360sweeper\\",
              "archive": "7z", "userAgent": "Silverdash360-Store/1 (Aurora-compatible; ...)"},
  "sizeText": "2.5MB",
  "attested": false,
  "via": {"id": "consolemods", "name": "ConsoleMods.org (Derf's Xbox 360 Homebrew Store)",
          "url": "https://consolemods.org/wiki/Xbox_360:Homebrew_Store"}
}
```

| Field | |
|---|---|
| `target` | The list's `type` and the item's `path`, as the feed gives them (`\` separators). |
| `install` | `Apps/<path>`, when the type is `App`, `Emulator`, `Homebrew` or `Game`, `path` is one folder and there's one file. Otherwise there's none, and Silverdash chooses a place from `target`: a drive that's there for `Usb0:`, a valid folder for the rest. |
| `package` | The first file: its `url`, the `path` it goes to, `archive: "7z"` when it is a 7z archive to extract there keeping its folders (otherwise the file is copied there as it is), and `userAgent` when the file is on the feed's host, which wants it sent. |
| `parts` | The other files, in order (`dataurlpart2`...), each as `package`. Absent when there's one. |
| `sizeText` | `itemSize`, as the feed writes it. |
| `summary`, `description`, `needs` | From `itemDescription`: cut at a word to 80 characters, the whole when cut, and "Your own copy of the game's files" when it says it requires purchased game files. |
| `source` | The GitHub repository, or a `Source: https://...` the description names, or the feed's page. |

There's no `launch`, `package.sha256` or `package.size`. What Silverdash does with them:
- **No hash, no check:** it downloads from the feed's address and trusts it, as Aurora does.
- **The executable:** after extracting, it looks for `.xex` files; when there are several, it shows them all for the
  player to pick (`default.xex` first).
- **Long names:** it shortens names longer than the console's 42 characters as it extracts.
- **The same folder:** two items may name the same folder (an official and a fixed version, say). Each is listed;
  installing one over the other is the player's choice.

The store refuses only items it can't describe: no `itemTitle`, no `path`, or a file address that isn't an `https`
address or is a wiki page rather than a file. `status.json` says why. When a list can't be read, its last good copy
stays.

### Keys

- **An item whose description names its GitHub repository** (`Source: https://github.com/owner/name`) is keyed by
  that repository, as a catalogue's app is. Its developer decides: registering the repository replaces the feed's
  listing with their own, in the same `Apps` folder, and "Remove my app" takes the feed's listing off too (`optedOut`).
- **Any other item** is keyed by its place in the feed. Its `id` is `<host>/<list>/<section>`, such as
  `consolemods.org/games/360sweeper`. Its `repoId` is a negative number made from that `id` (the first 6 bytes of its
  SHA-256, negated), so it can never be a GitHub repository's, and it stays the same while the section keeps its name.
  Silverdash must read `repoId` as a signed 64-bit number. A section the feed renames is a new item. These items have
  no developer the store can check, so it is the store's owner who takes one off: `blocklist.json`'s `repos` takes
  its `id`.
