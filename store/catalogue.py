"""Reads the catalogues sources.json names (xenosworks's Homebrew App Catalogue) into store entries.

A catalogue is taken only when its serial is no lower than the last one taken, so an old copy can't bring back older
versions. Each
app is keyed by the GitHub repository its "source" names, as a registered app is: when that repository is registered
here, its own listing replaces the catalogue's, and when its developer asks for it to be taken off, the catalogue's
goes too (store/crawl.py). Each package is downloaded once and checked as a registered app's is, and against the size
and SHA-256 the catalogue gives."""
import json
import os
import re
import shutil
import tempfile
import urllib.parse

from . import checks
from . import release as rel
from .github import GitHubError

MAX_CATALOGUE = 4 << 20
GITHUB_REPO = re.compile(r'^https://github\.com/([A-Za-z0-9-]{1,39})/([A-Za-z0-9._-]{1,100}?)(?:\.git)?/?$')
RELEASE_ASSET = re.compile(r'^https://github\.com/([^/]+)/([^/]+)/releases/download/([^/]+)/[^/]+$')
SHA256 = re.compile(r'^[0-9a-f]{64}$')


def read(api, source, cache, workdir, log=print):
    """-> (candidates, problems). A candidate: {'repoId', 'repo', 'catalogueId', 'entry' or None, 'problems'}.
    problems are the catalogue's own (unreadable, an older serial): then the last good catalogue's candidates are
    given."""
    seen = cache.setdefault('catalogues', {}).setdefault(source['id'], {})
    previous = seen.get('candidates', [])
    try:
        data, etag = api.fetch(source['url'], MAX_CATALOGUE, seen.get('etag'))
    except (GitHubError, ValueError, OSError) as e:
        return previous, ['The catalogue couldn\'t be downloaded (%s); its last good copy stays.' % e]
    if data is None and 'candidates' in seen:
        return previous, []
    try:
        catalogue = json.loads(data)
        serial = catalogue['serial']
        apps = catalogue['apps']
        if not isinstance(serial, int) or not isinstance(apps, list):
            raise ValueError('no serial or apps')
    except (ValueError, KeyError, TypeError) as e:
        return previous, ['It isn\'t a catalogue the store can read (%s); its last good copy stays.' % e]
    if serial < seen.get('serial', -1):
        return previous, ['Its serial, %d, is older than the %d taken before; the newer copy stays.'
                          % (serial, seen['serial'])]
    candidates = []
    for app in apps:
        try:
            candidates.append(candidate(api, source, app, cache, workdir))
        except GitHubError:
            raise
        except Exception as e:  # noqa: BLE001 - one entry's surprise mustn't drop the others
            candidates.append({'repoId': None, 'repo': str(app.get('source')), 'catalogueId': str(app.get('id')),
                               'entry': None, 'problems': ['The store failed reading it (%s: %s).'
                                                           % (type(e).__name__, e)]})
    # A package that couldn't be downloaded is tried again next time: so is the catalogue, though unchanged.
    retry = any(c.pop('transient', False) for c in candidates)
    seen.update(etag=None if retry else etag, serial=serial, candidates=candidates)
    return candidates, []


def summary_of(sentence):
    """A catalogue's sentence as the store's one-line summary (80 characters), cut at a word if it must be."""
    sentence = ' '.join(sentence.split())
    if len(sentence) <= 80:
        return sentence
    cut = sentence[:79].rsplit(' ', 1)[0].rstrip(',;:')
    return cut + '…'


def candidate(api, source, app, cache, workdir):
    cid = app.get('id') if isinstance(app.get('id'), str) else '?'
    out = {'repoId': None, 'repo': str(app.get('source')), 'catalogueId': cid, 'entry': None, 'problems': []}
    m = GITHUB_REPO.match(app.get('source') or '')
    if not m:
        out['problems'].append('Its source isn\'t a GitHub repository, which the store keys apps by.')
        return out
    try:
        repo, _ = api.get('/repos/%s/%s' % m.groups())
    except GitHubError as e:
        if e.status == 404:
            out['problems'].append('GitHub has no public repository %s/%s.' % m.groups())
            return out
        raise
    out['repoId'], out['repo'] = repo['id'], repo['full_name']
    problems = out['problems']
    if not re.match(r'^[a-z0-9-]{1,32}$', cid):
        problems.append('Its id isn\'t one the store can use as its Apps folder.')
    for key in ('name', 'version', 'sentence', 'launch'):
        if not isinstance(app.get(key), str) or not app[key].strip():
            problems.append('Its "%s" is missing.' % key)
    package = app.get('package') or {}
    url, size, sha = package.get('url'), package.get('size'), package.get('sha256')
    if not (isinstance(url, str) and url.startswith('https://') and isinstance(size, int) and
            isinstance(sha, str) and SHA256.match(sha)):
        problems.append('Its package has no address, size or SHA-256.')
    if problems:
        return out
    launch = app['launch']
    if fatx_launch_problem(launch):
        problems.append('Its "launch" isn\'t a .xex at the package\'s root.')
        return out

    store = cache.setdefault('assets', {})
    key = 'sha256:%s:%s' % (sha, launch)
    facts = store.get(key)
    if facts is None:
        facts = check_package(api, repo, url, size, sha, launch, workdir)
        if facts.pop('transient', False):
            out['transient'] = True
        else:
            store[key] = facts
    problems += facts['problems']
    if problems:
        return out

    entry = {
        'id': repo['full_name'],
        'repoId': repo['id'],
        'name': app['name'].strip()[:40],
        'version': app['version'].strip()[:32],
        'category': source.get('categories', {}).get(app.get('category'), 'apps'),
        'format': 'xex',
        'platform': 'xbox360',
        'summary': summary_of(app['sentence']),
        'author': (app.get('author') or repo['owner']['login']).strip(),
        'source': repo['html_url'],
        'install': 'Apps/' + cid,
        'launch': launch,
        'package': {'url': url, 'size': size, 'unpacked': facts.get('unpacked'), 'sha256': sha},
        'attested': bool(facts.get('attested')),
        'via': {'id': source['id'], 'name': source['name'], 'url': source['url']},
    }
    description = []
    if entry['summary'] != ' '.join(app['sentence'].split()):
        description.append(' '.join(app['sentence'].split()))
    if isinstance(app.get('changes'), str) and app['changes'].strip():
        description.append('What\'s new: ' + app['changes'].strip())
    if description:
        entry['description'] = '\n\n'.join(description)[:4000]
    if isinstance(app.get('needs'), str) and app['needs'].strip() and app['needs'].strip().lower() != 'nothing':
        entry['needs'] = app['needs'].strip()[:80]
    if isinstance(app.get('license'), str) and app['license'].strip():
        entry['license'] = app['license'].strip()[:64]
    r = RELEASE_ASSET.match(url)
    if r:
        entry['releaseUrl'] = 'https://github.com/%s/%s/releases/tag/%s' % r.groups()
    if isinstance(app.get('screenshot'), str) and app['screenshot'].strip():
        entry['screenshots'] = [urllib.parse.urljoin(source['url'], app['screenshot'].strip())]
    out['entry'] = entry
    return out


def fatx_launch_problem(launch):
    return '/' in launch or '\\' in launch or not launch.lower().endswith('.xex') or checks.fatx_name_problem(launch)


def check_package(api, repo, url, size, sha, launch, workdir):
    facts = {'problems': []}
    if size > checks.MAX_UNPACKED:
        facts['problems'].append('Its package is larger than 1 GB.')
        return facts
    folder = tempfile.mkdtemp(dir=workdir)
    path = os.path.join(folder, 'package.zip')
    try:
        try:
            got_size, got_sha = api.download(url, path, checks.MAX_UNPACKED)
        except ValueError as e:
            facts['problems'].append('Its package is %s.' % e)
            return facts
        except Exception as e:  # noqa: BLE001
            facts['problems'].append('Its package couldn\'t be downloaded (%s); tried again next time.' % e)
            facts['transient'] = True
            return facts
        if (got_size, got_sha) != (size, sha):
            facts['problems'].append('Its package isn\'t the one the catalogue gives: %d bytes, SHA-256 %s.'
                                     % (got_size, got_sha))
            return facts
        info, problems = checks.check_package(path, 'xex', None, launch)
        facts.update(info)
        facts['problems'] += problems
        if not problems:
            verdict = rel.attested(path, repo['full_name'])
            facts['attested'] = bool(verdict)
            if verdict is None:
                facts['transient'] = True
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return facts
