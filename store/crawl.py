"""Builds the store's site from the registered repositories' latest releases:

    python -m store.crawl [--site site] [--only REPO_ID]

Reads apps.json, blocklist.json and reserved.json beside this folder, and the site's last index.json and cache.json
(the published branch, checked out as the site folder). Writes index.json, status.json, cache.json and the web page
(web.py) there. An app whose new release fails a check keeps its last good release in the index; status.json says why."""
import argparse
import datetime
import json
import os
import sys

from . import catalogue
from . import checks
from . import feeds
from . import release as rel
from . import web
from .github import Api, GitHubError

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load(path, default):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save(path, data):
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
        f.write('\n')
    os.replace(tmp, path)


def now():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')


class Blocklist:
    def __init__(self, data):
        self.repos = {str(r).lower() for r in data.get('repos', [])}
        self.users = {u.lower() for u in data.get('users', [])}
        self.releases = {int(r) for r in data.get('releases', [])}

    def repo(self, repo_id, full_name, owner):
        return str(repo_id) in self.repos or full_name.lower() in self.repos or owner.lower() in self.users

    def release(self, release_id):
        return release_id in self.releases


def fetch(api, repo_id, cache):
    """repoId -> (repo, latest release or None, problem or None), through the ETag cache."""
    seen = cache.setdefault('repos', {}).setdefault(str(repo_id), {})
    try:
        repo, etag = api.get('/repositories/%d' % repo_id, seen.get('repoEtag'))
        if repo is not None:
            seen['repo'] = {k: repo[k] for k in ('id', 'full_name', 'name', 'html_url', 'private', 'archived',
                                                 'disabled', 'fork')}
            seen['repo']['owner'] = {'login': repo['owner']['login'], 'id': repo['owner']['id']}
            seen['repoEtag'] = etag
        repo = seen.get('repo')
    except GitHubError as e:
        if e.status == 404:
            return None, None, 'The repository is gone or private.'
        raise
    try:
        latest, etag = api.get('/repositories/%d/releases/latest' % repo_id, seen.get('releaseEtag'))
        if latest is not None:
            seen['release'] = {k: latest.get(k) for k in ('id', 'tag_name', 'html_url', 'published_at')}
            seen['release']['assets'] = [{k: a.get(k) for k in ('id', 'name', 'size', 'updated_at', 'state',
                                                                   'browser_download_url')}
                                         for a in latest.get('assets', [])]
            seen['releaseEtag'] = etag
        return repo, seen.get('release'), None
    except GitHubError as e:
        if e.status == 404:
            seen.pop('release', None)
            seen.pop('releaseEtag', None)
            return repo, None, 'The repository has no release (drafts and pre-releases don\'t count).'
        raise


def crawl(site, api, only=None, log=print, root=ROOT):
    registry = load(os.path.join(root, 'apps.json'), {'apps': []})
    apps = registry['apps']
    opted_out = {o['repoId'] for o in registry.get('optedOut', [])}
    source_file = load(os.path.join(root, 'sources.json'), {})
    sources = [(s, catalogue) for s in source_file.get('catalogues', [])] + \
        [(s, feeds) for s in source_file.get('feeds', [])]
    blocked = Blocklist(load(os.path.join(root, 'blocklist.json'), {}))
    reserved = load(os.path.join(root, 'reserved.json'), {})
    cache = load(os.path.join(site, 'cache.json'), {})
    # Without serve_from's copies of an entry in the other categories, made anew each time.
    old_all = [a for a in load(os.path.join(site, 'index.json'), {'apps': []})['apps'] if 'copyOf' not in a]
    old_index = {a['repoId']: a for a in old_all if 'via' not in a}
    old_catalogue = {(a['via']['id'], a['repoId']): a for a in old_all if 'via' in a}
    install_hint = {a['repoId']: a.get('install') for a in old_all}
    old_status_file = load(os.path.join(site, 'status.json'), {'repos': []})
    old_status = {(s['repoId'], s.get('via')): s for s in old_status_file['repos']}
    claims = rel.Claims(reserved.get('ids', ()), reserved.get('assemblyPrefixes', ()))
    names = {a['repoId']: a['repo'] for a in apps}
    listed, statuses, catalogue_statuses = [], [], []
    workdir = os.path.join(site, '..', '.crawl-tmp')
    os.makedirs(workdir, exist_ok=True)

    # The catalogues first: what they list decides which Apps folders are still in use.
    read = []
    for source, reader in sources:
        try:
            candidates, problems = reader.read(api, source, cache, workdir, log)
        except GitHubError as e:
            if reader is feeds:
                lists = cache.get('feeds', {}).get(source['id'], {}).get('lists', {})
                candidates = [c for lst in lists.values() for c in lst.get('candidates', [])]
            else:
                candidates = cache.get('catalogues', {}).get(source['id'], {}).get('candidates', [])
            problems = ['GitHub didn\'t answer (%s); its last good copy stays.' % e]
        read.append((source, candidates))
        status = {'id': source['id'], 'name': source['name'], 'url': source['url'], 'problems': problems}
        if reader is catalogue:
            status['serial'] = cache.get('catalogues', {}).get(source['id'], {}).get('serial')
        catalogue_statuses.append(status)
        log('%s: %d apps%s' % (source['id'], len(candidates), ''.join('\n  - ' + p for p in problems)))

    # An installed xex or exe app keeps its folder, whoever lists it now, while it's still listed by someone.
    present = {a['repoId'] for a in apps} | {c['repoId'] for _, cs in read for c in cs
                                            if c['repoId'] is not None and c['repoId'] not in opted_out}
    for a in old_all:
        if a.get('format') in checks.PROGRAMS and a['repoId'] in present and '/' in a.get('install', ''):
            claims.owner.setdefault(('folder', a['install'].split('/', 1)[1].lower()), a['repoId'])

    def keep_previous(status, previous, repo_id):
        if previous and not claims.conflicts(previous, repo_id, names):
            claims.take(previous, repo_id)
            listed.append(previous)
            status['listed'] = True
            status['listedRelease'] = previous['release']

    for app in apps:
        repo_id = app['repoId']
        previous = old_index.get(repo_id)
        status = {'repoId': repo_id, 'repo': app['repo'], 'listed': False, 'problems': []}
        if only is not None and repo_id != only:
            # Not crawled this time: as it was.
            if previous and not claims.conflicts(previous, repo_id, names):
                claims.take(previous, repo_id)
                listed.append(previous)
            statuses.append(old_status.get((repo_id, None), status))
            continue
        try:
            crawl_one(api, app, previous, old_status.get((repo_id, None)), status, cache, claims, names, blocked,
                      listed, workdir, install_hint.get(repo_id))
        except GitHubError as e:
            # GitHub didn't answer: keep what was listed, try again next time.
            status['problems'] = ['GitHub didn\'t answer (%s); checked again next time.' % e]
            keep_previous(status, previous, repo_id)
        except Exception as e:  # noqa: BLE001 - one repository's surprise mustn't stop the store
            status['problems'] = ['The store failed checking it (%s: %s); checked again next time.'
                                  % (type(e).__name__, e)]
            keep_previous(status, previous, repo_id)
        statuses.append(status)
        log('%s: %s%s' % (status['repo'], 'listed' if status['listed'] else 'not listed',
                          ''.join('\n  - ' + p for p in status['problems'])))

    # Then the catalogues' apps: an app listed on its own (registered by its developer) replaces its catalogue
    # entry, and one its developer took off the store stays off.
    listed_ids = {a['repoId'] for a in listed}
    for source, candidates in read:
        for c in candidates:
            rid = c['repoId']
            status = {'repoId': rid, 'repo': c['repo'], 'via': source['id'], 'catalogueId': c['catalogueId'],
                      'listed': False, 'problems': list(c['problems'])}
            statuses.append(status)
            if rid is not None and rid in listed_ids:
                status['problems'] = []
                status['replacedBy'] = 'its own listing'
                continue
            if rid is not None and rid in opted_out:
                status['problems'] = ['Its developer took it off the store.']
                continue
            owner = c['repo'].split('/')[0]
            if rid is not None and blocked.repo(rid, c['repo'], owner):
                status['problems'] = ['The store\'s owner has taken it off the store.']
                continue
            if rid is None:
                continue
            names.setdefault(rid, c['repo'])
            chosen, entry = None, c['entry']
            previous = old_catalogue.get((source['id'], rid))
            changed = checks.kind_change(previous, entry)
            if changed:
                status['problems'].append(changed)
            elif entry:
                clash = claims.conflicts(entry, rid, names)
                if clash:
                    status['problems'] += clash
                else:
                    chosen = entry
            if chosen is None and previous and not c.get('final') and not claims.conflicts(previous, rid, names):
                # Keep the last good one: a package that couldn't be fetched, or a new version that fails.
                chosen = previous
                status['listedVersion'] = previous['version']
            if chosen:
                claims.take(chosen, rid)
                listed.append(chosen)
                listed_ids.add(rid)
                status['listed'] = True
            log('%s (%s): %s%s' % (c['repo'], source['id'], 'listed' if status['listed'] else 'not listed',
                                   ''.join('\n  - ' + p for p in status['problems'])))

    # The time changes only with what's listed or found, so a run that finds nothing new changes no file but the
    # cache, and the site isn't published again.
    for s in statuses:
        old = old_status.get((s['repoId'], s.get('via')))
        same = old is not None and {k: v for k, v in old.items() if k != 'checked'} == \
            {k: v for k, v in s.items() if k != 'checked'}
        s['checked'] = old['checked'] if same and 'checked' in old else s.get('checked') or now()
    # A source with a section of its own (sources.json's "section") has its apps listed apart, under its name: the
    # web page's heading and Silverdash's category. Set here, so a source's kept or cached entries have it too.
    sections, section_of = [], {}
    for source, _ in sources:
        if source.get('section'):
            sections.append(dict(source['section'], url=source.get('page') or source['url']))
            section_of[source['id']] = source['section']['id']
    for a in listed:
        # Every entry says what it runs on, catalogues' and feeds' and those kept from an earlier index too.
        a.setdefault('platform', checks.default_platform(a.get('format')))
        a.pop('section', None)
        if a.get('via') and a['via']['id'] in section_of:
            a['section'] = section_of[a['via']['id']]
    serve_from(listed, load(os.path.join(root, 'minimum.json'), {}).get('silverdash'))
    old_files = (load(os.path.join(site, 'index.json'), {}), old_status_file)
    changed = old_files[0].get('apps') != listed or old_files[1].get('repos') != statuses or \
        old_files[1].get('catalogues', []) != catalogue_statuses or old_files[0].get('sections', []) != sections
    generated = now() if changed or 'generated' not in old_files[0] else old_files[0]['generated']
    save(os.path.join(site, 'index.json'), {'schema': 1, 'generated': generated, 'sections': sections,
                                            'apps': listed})
    save(os.path.join(site, 'status.json'), {'schema': 1, 'generated': generated, 'catalogues': catalogue_statuses,
                                             'repos': statuses})
    keep = {rel.asset_key(a) for s in cache.get('repos', {}).values() for a in s.get('release', {}).get('assets', [])}
    keep |= {'sha256:%s:%s' % (c['entry']['package']['sha256'], c['entry']['launch'])
             for _, cs in read for c in cs if c.get('entry') and 'sha256' in c['entry']['package']}
    cache['assets'] = {k: v for k, v in cache.get('assets', {}).items() if k in keep}
    save(os.path.join(site, 'cache.json'), cache)
    web.write(site, [a for a in listed if 'copyOf' not in a], statuses, generated, sections)
    open(os.path.join(site, '.nojekyll'), 'w').close()
    return listed, statuses


def serve_from(listed, oldest):
    """Hides the console's entries from Silverdash versions below oldest (minimum.json's "silverdash"), all but the
    ones made for those versions.

    A Silverdash360 doesn't list an entry whose "minSilverdash" is above its own version, so every entry that runs on
    the console gets at least oldest as its "minSilverdash". One whose "maxSilverdash" is below oldest is for the old
    versions alone, a plugin that updates them, say, and stays as it is: it is all they list. What the entry said
    itself is kept as "minSilverdashOwn", and put back when the minimum is lowered or taken away. Windows entries
    are left alone: a PC's Silverdash updates itself.

    Such an entry for the old versions is then all their store has, and is put where it's found whichever category is
    opened: a copy of it in every other category, the same but for "category" and "copyOf", its own category. A
    Silverdash360 takes entries of one "repoId" for one app, installed once. The copies are made anew each time, and
    are not on the website."""
    listed[:] = [a for a in listed if 'copyOf' not in a]
    for a in list(listed):
        if 'minSilverdashOwn' in a:
            own = a.pop('minSilverdashOwn')
            if own:
                a['minSilverdash'] = own
            else:
                a.pop('minSilverdash', None)
        if not oldest or a.get('platform') == 'windows':
            continue
        if a.get('maxSilverdash') and checks.padded_version(a['maxSilverdash']) < checks.padded_version(oldest):
            if 'via' not in a:
                listed.extend(dict(a, category=c, copyOf=a.get('category')) for c in checks.CATEGORIES
                              if c != a.get('category'))
            continue
        if not a.get('minSilverdash') or checks.padded_version(a['minSilverdash']) < checks.padded_version(oldest):
            a['minSilverdashOwn'] = a.get('minSilverdash') or ''
            a['minSilverdash'] = oldest


def crawl_one(api, app, previous, old_status, status, cache, claims, names, blocked, listed, workdir,
              install_hint=None):
    """Checks one registered repository, filling in status and adding its entry to listed."""
    repo_id = app['repoId']
    repo, latest, problem = fetch(api, repo_id, cache)
    if repo:
        names[repo_id] = repo['full_name']
        status['repo'] = repo['full_name']
    if repo and blocked.repo(repo_id, repo['full_name'], repo['owner']['login']):
        status['problems'] = ['The store\'s owner has taken it off the store.']
        return
    seen = cache['repos'][str(repo_id)]
    keys = sorted(rel.asset_key(a) for a in latest['assets']) if latest else None
    candidate, problems = None, []
    if problem:
        problems = [problem]
    elif repo.get('disabled'):
        problems = ['The repository is disabled.']
    elif blocked.release(latest['id']):
        problems = ['The store\'s owner has taken release %s off the store.' % latest.get('tag_name')]
    elif previous and previous['release'] == latest['id'] and seen.get('checkedAssets') == keys \
            and not status_changed(old_status):
        # The release and its assets as they were when it passed: nothing to check again.
        candidate = dict(previous, id=repo['full_name'], source=repo['html_url'], author=repo['owner']['login'])
    else:
        candidate, problems = rel.check(api, repo, latest, cache, workdir)
        if problems:
            candidate = None
        else:
            seen['checkedAssets'] = keys
    if latest:
        status['release'] = latest['id']
        status['tag'] = latest.get('tag_name')
    changed = checks.kind_change(previous, candidate)
    if changed:
        # Not listed: the release before it stays, if it still can.
        candidate, problems = None, problems + [changed]

    chosen = None
    if candidate:
        folders = {k[1] for k in claims.owner if k[0] == 'folder' and claims.owner[k] != repo_id}
        rel.place(candidate, repo['name'], folders, install_hint)
        clash = claims.conflicts(candidate, repo_id, names)
        if clash:
            problems += clash
        else:
            chosen = candidate
    if chosen is None and previous and repo and not problem and not blocked.release(previous['release']) \
            and previous['release'] != (latest or {}).get('id'):
        # Keep the last good release, if it still fits among the others. (Not one whose assets changed since: its
        # recorded hash would be wrong.)
        if not claims.conflicts(previous, repo_id, names):
            chosen = dict(previous, id=repo['full_name'], source=repo['html_url'], author=repo['owner']['login'])
            status['listedRelease'] = previous['release']
    if chosen:
        claims.take(chosen, repo_id)
        listed.append(chosen)
        status['listed'] = True
    status['problems'] = problems


def status_changed(old):
    # A release that failed before is checked again: the store's own checks may have changed.
    return old is not None and bool(old.get('problems'))


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--site', default='site')
    p.add_argument('--only', type=int)
    a = p.parse_args()
    os.makedirs(a.site, exist_ok=True)
    listed, statuses = crawl(a.site, Api(), a.only)
    print('%d listed of %d checked' % (len(listed), len(statuses)))


if __name__ == '__main__':
    sys.exit(main())
