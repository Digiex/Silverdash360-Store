# Silverdash360 store

Homebrew for [Silverdash360](https://github.com/Digiex/Silverdash360): apps, games, plugins and dashboard shells,
straight from their developers' GitHub releases.

The store doesn't host apps and nobody approves them. A developer registers a repository once, and from then on
every release the repository publishes is checked and listed by the store's workflow, within half an hour. The store
also lists the apps of xenosworks's [Homebrew App Catalogue](https://github.com/xenosworks/homebrew-app-catalogue)
([FORMAT.md](FORMAT.md), "Catalogues"), and of the [ConsoleMods.org](https://consolemods.org/wiki/Xbox_360:Homebrew_Store)
lists that Derf's Xbox 360 Homebrew Store installs from, with Derf's agreement ([FORMAT.md](FORMAT.md), "Feeds"):
those are listed as the lists give them, without the store downloading or checking their packages. The
store publishes what it found as one file, `index.json`, on GitHub Pages. Silverdash reads that file, and downloads
apps from the releases themselves.

## Listing your app

1. **Publish a release** with two assets:
   - `silverdash-app.json`, the manifest: name, version, category, format, a summary, and optionally an icon,
     screenshots and a description (it can be named `app-manifest.json` instead);
   - your package: a zip, or the `.xex` or `.exe` itself when the app is that one file.

   [FORMAT.md](FORMAT.md) describes both. There are five categories, `apps`, `games`, `plugins`, `shells` and
   `dashlaunch`, and five formats:
   - `xex`: an app that runs on its own on the console (`default.xex` and its files);
   - `exe`: a program for a Windows PC, for Silverdash360 for Windows;
   - `plugin`: a Silverdash plugin, which runs inside Silverdash;
   - `shell`: a Silverdash dashboard shell;
   - `dashlaunch`: a DashLaunch plugin, a `.xex` that DashLaunch loads as the console starts. It has a category
     of its own, `dashlaunch`.

   Apps and games can be an `xex`, an `exe` or a `plugin`. The manifest's `platform` says what it runs on: an `xex`
   runs on the Xbox 360 (`xbox360`), an `exe` on Windows (`windows`), and a plugin or shell on the console and on Silverdash360 for Windows alike
   (`managed`) unless it says `xbox360` or `windows`.
2. **Open an "Add my app" issue** here, naming your repository. The store's workflow checks the request and the
   release, answers on the issue and closes it, usually within a couple of minutes. It needs:
   - you to own the repository, to have published its latest release, or to be named in its manifest's
     `maintainers` (for an organisation's repository whose releases a workflow publishes);
   - your GitHub account to be at least 30 days old;
   - the latest release to pass every check in [FORMAT.md](FORMAT.md).

   If something fails, the answer says what. Fix it, publish a new release and reopen the issue.

That's all. **Updates need nothing more:** publish a release and the store picks it up. If a release fails a check,
the store keeps your last good release listed and says what failed on its
[status page](https://digiex.github.io/Silverdash360-Store/status.json).

To take your app off the store, open a "Remove my app" issue.

**Already in the Homebrew App Catalogue?** Registering your repository here replaces the catalogue's listing with
your own, which then updates itself from your releases, in the same `Apps` folder. "Remove my app" takes the
catalogue's listing off the store too, and it stays off unless you register it again.

**Listed from ConsoleMods.org?** The same goes for an app whose ConsoleMods.org description names its GitHub repository
(`Source: https://github.com/you/app`). An app whose description names none is keyed by its place in the list. To have
it replaced by your own listing, register your repository and ask ConsoleMods.org to add that `Source:` line.

### Built from source

The store marks an app "built from source" when its package has a GitHub build provenance attestation from the app's
own repository. That proves the release's zip came from that repository's workflow, not from someone's PC.

**An app made with the Xbox 360 Homebrew App Development Kit** has it all: `dotnet new xbox360app` makes the
manifest and a release workflow, and pushing a tag builds, attests and publishes a release
([the kit's store page](https://digiex.github.io/Xbox360ADK/store/)).

Otherwise, add this to the workflow that builds your release:

```yaml
permissions:
  contents: write
  id-token: write
  attestations: write
steps:
  # ... build the package ...
  - uses: actions/attest-build-provenance@v2
    with:
      subject-path: MyApp-1.0.0.zip
```

### The rules

- Only list what you may distribute. Nothing taken from Microsoft's software, art or sounds.
- Nothing that harms consoles or their owners' data, or hides what it does.

Apps run with the console's full access: Silverdash can't sandbox them. The store checks a package's shape, not
what its code does. Silverdash's store page is to show who published each app and whether it was built from source,
and to refuse a download whose hash differs from the one the store recorded. To report an app, open a "Report an app" issue. The
store's owner can take any repository, release or account off the store (`blocklist.json`).

## How it works

| Part | What it does |
|---|---|
| `apps.json` | The registered repositories, in registration order, and those their developers took off (`optedOut`). Only the registration workflow changes it. |
| `sources.json` | The catalogues and feeds whose apps the store lists too, and how their categories map to the store's. |
| `blocklist.json` | Repositories (`owner/name` or GitHub's number for them), accounts, and releases taken off the store. |
| `reserved.json` | More plugin and shell ids, and assembly name prefixes, kept from everyone. |
| `store/crawl.py` | Checks each registered repository's latest release and writes the site: `index.json`, `status.json`, `index.html`. |
| `store/catalogue.py` | Reads a catalogue into store entries. |
| `store/feeds.py` | Reads an INI feed (ConsoleMods.org's lists) into store entries. |
| `store/register.py` | Handles "Add my app" and "Remove my app" issues. |
| `store/checks.py` | The manifest, package and picture checks. |
| `.github/workflows/crawl.yml` | Builds the store every 30 minutes, when registration asks, and when the lists change, and publishes it on the `gh-pages` branch. |
| `.github/workflows/register.yml` | Runs registration on new and reopened issues with the `register` or `remove` label. |

Some details:
- **Requests cost no rate limit when nothing changed.** The crawler asks GitHub with the last answer's ETag, so an
  unchanged repository or release comes back as 304, which isn't counted. A package is downloaded once per asset, to
  take its hash and check it; `cache.json` on the site remembers what was found.
- **The site changes only with what's listed.** A run that finds nothing new publishes nothing. The `gh-pages`
  branch is one commit, replaced each time.
- **Issues are untrusted text.** The workflows pass an issue's author and body to Python through the environment,
  never into a shell command.
- **Names are first come, first served.** Plugin ids, plugin assembly names, shell ids and `Apps` folders are shared by
  everything on a console, so each belongs to the first repository registered with it (FORMAT.md).

## Running the store

Once, after creating the repository on GitHub:
1. **Labels:** create `register`, `remove` and `report`. The issue forms add them, but only labels that exist.
2. **Pages:** after the first build has made the `gh-pages` branch, set Settings → Pages → Source to "Deploy from a
   branch", `gh-pages`, `/ (root)`.
3. **Actions:** under Settings → Actions → General, allow workflows read and write permissions. If `main` is
   protected, let GitHub Actions push to it: the registration workflow commits `apps.json` there.

To take something off the store, add it to `blocklist.json` and push. The next build drops it.

GitHub turns off a public repository's scheduled workflows after 60 days with no activity in it. If the store goes that
long with no registration and no change, turn "Build the store" back on under Actions. Registrations still run
meanwhile, and each one builds the store.

To work on the store:

```sh
python -m unittest discover -s tests -t .      # the checks, crawler and registration against a fake GitHub
GITHUB_TOKEN=... python -m store.crawl --site site
```

It needs Python 3.10 or later and nothing else.

**Leaving old Silverdash versions only what is made for them.** `minimum.json` beside `apps.json`, with
`{ "silverdash": "1.1.1" }`, gives every entry that runs on the console at least that `minSilverdash`, so a
Silverdash360 below it lists none of them. An entry whose `maxSilverdash` is below the minimum is left as it is:
it is for those versions alone, such as the plugin that updates them, and is all they list. It is then also
copied into every other category (`copyOf` in `index.json` marks a copy, which the website leaves out), so those
versions find it whichever category they open. Windows entries
aren't touched. The next crawl applies it; taking the file away puts every entry back as its app wrote it
(`minSilverdashOwn` in `index.json` keeps that). It is 1.2.0 now: 1.1.0 can't update itself on a console, and lists the plugin that does.

## Thanks

To **Derf**, whose [Xbox 360 Homebrew Store](https://consolemods.org/wiki/Xbox_360:Homebrew_Store) and the
ConsoleMods.org lists behind it the store reads, with their agreement; and to xenosworks's Homebrew App Catalogue.

## License

The store's code, workflows and documentation are under the PolyForm Noncommercial License 1.0.0
([LICENSE.md](LICENSE.md)). The apps it lists are their developers', under their own licenses.

## The web page

`store/web.py` makes the store's page from the same entries as `index.json`, with its files from `store/web`. Its look is
the Silverdash360 website's: `site.css`, `site.js`, `words.json` and `favicon.png` are copied from that repository by its
`tools/site_words.py`, so change them there. `store.css` and `store.js`, the filters and an item's details, are the
store's own. Filters are in the address (`?platform=windows&category=games`), and so is an item (`#owner/repository`).
