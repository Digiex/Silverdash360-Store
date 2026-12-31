"""Checks one repository's latest release and makes its index entry. The crawler and registration both use it."""
import os
import shutil
import subprocess
import tempfile

from . import checks

# Ids Silverdash uses itself: the built-in shell and the sections plugins' shelves can't take.
BUILT_IN_IDS = ('hub', 'home', 'games', 'apps', 'media', 'me', 'settings', 'shells', 'plugins')
RESERVED_ASSEMBLY_PREFIXES = ('System', 'Microsoft', 'Avalonia', 'Adk360', 'Silverdash360', 'SkiaSharp',
                              'HarfBuzzSharp', 'MicroCom', 'SharpCompress', 'adkmedia', 'mscorlib', 'netstandard',
                              'WindowsBase')


def asset_key(a):
    return '%s:%s:%s' % (a['id'], a.get('updated_at'), a['size'])


def attested(path, repo):
    """True when gh verifies a build provenance attestation for the file from repo's own workflows, False when it
    doesn't, None when it couldn't ask (no gh, a timeout): then the answer isn't kept, and it's asked again."""
    gh = shutil.which('gh')
    if not gh:
        return None
    try:
        r = subprocess.run([gh, 'attestation', 'verify', path, '--repo', repo], capture_output=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode == 0:
        return True
    out = (r.stdout + r.stderr).decode('utf-8', 'replace').lower()
    # GitHub answers 404 when the file has none, and gh says so when one doesn't match; anything else (the network,
    # GitHub's other errors) is worth asking again.
    definite = ('http 404', 'no attestations found', 'verification failed', 'failed to verify')
    return False if any(d in out for d in definite) else None


class Claims:
    """Names shared by everything on a console, each owned by one repository (FORMAT.md, "first come")."""

    def __init__(self, extra_ids=(), extra_prefixes=()):
        self.owner = {}
        self.ids = set(BUILT_IN_IDS) | set(extra_ids)
        self.prefixes = tuple(RESERVED_ASSEMBLY_PREFIXES) + tuple(extra_prefixes)

    def conflicts(self, entry, repo_id, names):
        """Problems if entry takes a name another repository owns. names: repoId -> repository name, for messages."""
        problems = []
        for kind, key in self.keys(entry):
            what = {'plugin': 'plugin id', 'assembly': 'assembly name', 'shell': 'shell id', 'folder': 'folder'}[kind]
            if kind in ('plugin', 'shell') and key in self.ids:
                problems.append('The %s %s is Silverdash\'s own.' % (what, key))
            elif kind in ('assembly', 'shell') and any(key == p.lower() or key.startswith(p.lower() + '.')
                                            for p in self.prefixes):
                problems.append('The %s %s starts with a name the console\'s own assemblies use.'
                                % (what, entry.get('assembly') if kind == 'assembly' else entry.get('shellId')))
            elif self.owner.get((kind, key), repo_id) != repo_id:
                other = self.owner[(kind, key)]
                problems.append('The %s %s belongs to %s, listed before it.' % (what, key, names.get(other, other)))
        return problems

    def take(self, entry, repo_id):
        for k in self.keys(entry):
            self.owner.setdefault(k, repo_id)

    @staticmethod
    def keys(entry):
        # A plugin id and a shell id can't be the same, as both name things on the same console's lists of ids.
        out = []
        if entry.get('pluginId'):
            out.append(('plugin', entry['pluginId'].lower()))
        if entry.get('assembly'):
            out.append(('assembly', entry['assembly'].lower()))
        if entry.get('shellId'):
            out.append(('shell', entry['shellId'].lower()))
        if entry.get('format') in checks.PROGRAMS and entry.get('install'):
            out.append(('folder', entry['install'].split('/', 1)[1].lower()))
        return out


def check(api, repo, release, cache, workdir=None):
    """repo and release as the API gives them -> (entry without its install folder, problems). cache['assets'] keeps
    what was learnt from each asset, by id, time and size, so a release is downloaded once."""
    problems = []
    assets = {a['name']: a for a in release.get('assets', []) if a.get('state', 'uploaded') == 'uploaded'}
    name = checks.manifest_name(assets)
    if name is None:
        return None, ['The latest release (%s) has no %s asset (or %s).'
                      % (release.get('tag_name'), checks.MANIFEST, checks.MANIFESTS[1])]
    try:
        data = api.read(assets[name]['browser_download_url'], checks.MAX_MANIFEST)
    except Exception as e:  # noqa: BLE001 - any failure is the developer's to see
        return None, ['%s couldn\'t be downloaded: %s.' % (name, e)]
    m, problems = checks.check_manifest(data, assets, name)
    if m is None:
        return None, problems
    entry = {
        'id': repo['full_name'],
        'repoId': repo['id'],
        'name': m['name'],
        'version': m['version'],
        'category': m['category'],
        'format': m['format'],
        'platform': m['platform'],
        'summary': m['summary'],
        'author': repo['owner']['login'],
        'source': repo['html_url'],
        'release': release['id'],
        'releaseUrl': release['html_url'],
        'published': release.get('published_at'),
    }
    for key in ('description', 'minSilverdash', 'maxSilverdash', 'license', 'homepage', 'needs', 'launch', 'dashlaunchPlugin'):
        if m.get(key):
            entry[key] = m[key]

    store = cache.setdefault('assets', {})
    if m['package'] and not problems:
        a = assets[m['package']]
        facts = store.get(asset_key(a))
        if facts is None or facts.get('format') != m['format'] or facts.get('version') != m['version'] or \
                facts.get('launch') != m.get('launch') or facts.get('plugin') != m.get('dashlaunchPlugin'):
            facts = package_facts(api, repo, a, m, workdir)
            if not facts.pop('transient', False):
                store[asset_key(a)] = facts
        problems += facts['problems']
        entry['package'] = {'url': a['browser_download_url'], 'size': facts.get('size'),
                            'unpacked': facts.get('unpacked'), 'sha256': facts.get('sha256')}
        if m['bare']:
            # Not an archive: the file itself, kept under this name in the app's folder.
            entry['package']['file'] = m['package']
        entry['attested'] = bool(facts.get('attested'))
        for key in ('pluginId', 'assembly', 'shellId'):
            if facts.get(key):
                entry[key] = facts[key]

    pictures = ([(m['icon'], 'The icon', True, checks.MAX_ICON, True)] if m.get('icon') else []) + \
        [(s, 'The screenshot %s' % s, False, checks.MAX_SCREENSHOT, False) for s in m['screenshots']]
    for name, what, png_only, limit, square in pictures:
        a = assets[name]
        key = asset_key(a)
        if key not in store:
            try:
                data = api.read(a['browser_download_url'], limit)
                store[key] = {'problems': [p for p in [checks.picture_problem(data, what, png_only, limit, square)]
                                           if p]}
            except ValueError:
                store[key] = {'problems': ['%s is larger than %d MB.' % (what, limit >> 20)]}
            except Exception as e:  # noqa: BLE001
                return entry, problems + ['%s couldn\'t be downloaded: %s.' % (what, e)]
        problems += store[key]['problems']
    if m.get('icon'):
        entry['icon'] = assets[m['icon']]['browser_download_url']
    if m['screenshots']:
        entry['screenshots'] = [assets[s]['browser_download_url'] for s in m['screenshots']]
    return entry, problems


def package_facts(api, repo, asset, manifest, workdir):
    facts = {'format': manifest['format'], 'version': manifest['version'], 'launch': manifest.get('launch'),
             'plugin': manifest.get('dashlaunchPlugin'), 'problems': []}
    if asset['size'] > checks.MAX_UNPACKED:
        facts['problems'].append('The package is larger than 1 GB.')
        return facts
    folder = tempfile.mkdtemp(dir=workdir)
    path = os.path.join(folder, 'package')
    try:
        try:
            facts['size'], facts['sha256'] = api.download(asset['browser_download_url'], path, checks.MAX_UNPACKED)
        except ValueError as e:
            facts['problems'].append('The package is %s.' % e)
            return facts
        except Exception as e:  # noqa: BLE001
            facts['problems'].append('The package couldn\'t be downloaded (%s); tried again next time.' % e)
            facts['transient'] = True
            return facts
        if manifest.get('bare'):
            info, problems = checks.check_program(path, manifest['format'])
        else:
            info, problems = checks.check_package(path, manifest['format'], manifest['version'],
                                                  manifest.get('launch') or 'default.xex',
                                                  manifest.get('dashlaunchPlugin'))
        facts.update(info)
        facts['problems'] += problems
        if not problems:
            verdict = attested(path, repo['full_name'])
            facts['attested'] = bool(verdict)
            if verdict is None:
                facts['transient'] = True
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return facts


def place(entry, repo_name, folders, previous_install=None):
    """Sets entry['install']. An xex or exe app keeps the folder it had; a new one gets a free one (folders: taken, lower)."""
    if entry['format'] == 'plugin':
        entry['install'] = 'Plugins/' + entry.get('pluginId', '')
    elif entry['format'] == 'shell':
        entry['install'] = 'Shells/%s.dll' % entry.get('shellId', '')
    else:
        # Apps for an app or a game, DashLaunch for a DashLaunch plugin; a folder's name is one app's in either.
        place_ = checks.PROGRAM_PLACES.get(entry['format'], 'Apps') + '/'
        if previous_install and previous_install.startswith(place_) and \
                previous_install[len(place_):].lower() not in folders:
            entry['install'] = previous_install
        else:
            entry['install'] = place_ + checks.install_folder(repo_name, folders)
