"""Builds the store's site from the registered repositories' latest releases:

    python -m store.crawl [--site site] [--only REPO_ID]

Reads apps.json, blocklist.json and reserved.json beside this folder, and the site's last index.json and cache.json
(the published branch, checked out as the site folder). Writes index.json, status.json, cache.json and index.html
there. An app whose new release fails a check keeps its last good release in the index; status.json says why."""
import argparse
import datetime
import html
import json
import os
import sys

from . import catalogue
from . import checks
from . import feeds
from . import release as rel
from .github import Api, GitHubError

# The web page's names for what an app runs on.
PLATFORM_NAMES = {'xbox360': 'Xbox 360', 'windows': 'Windows', 'managed': 'Xbox 360 and Windows'}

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
    old_all = load(os.path.join(site, 'index.json'), {'apps': []})['apps']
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

    # An installed xex app keeps its folder, whoever lists it now, while it's still listed by someone.
    present = {a['repoId'] for a in apps} | {c['repoId'] for _, cs in read for c in cs
                                            if c['repoId'] is not None and c['repoId'] not in opted_out}
    for a in old_all:
        if a.get('format') == 'xex' and a['repoId'] in present and a.get('install', '').startswith('Apps/'):
            claims.owner.setdefault(('folder', a['install'][5:].lower()), a['repoId'])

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
            if entry:
                clash = claims.conflicts(entry, rid, names)
                if clash:
                    status['problems'] += clash
                else:
                    chosen = entry
            previous = old_catalogue.get((source['id'], rid))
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
    with open(os.path.join(site, 'index.html'), 'w', encoding='utf-8', newline='\n') as f:
        f.write(page(listed, statuses, generated, sections))
    open(os.path.join(site, '.nojekyll'), 'w').close()
    return listed, statuses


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


def page(listed, statuses, generated, sections=()):
    """A plain page of what's in the store, for browsers: the store's own categories, then each section's."""
    e = html.escape
    rows = []
    groups = [('h2', cat.capitalize(), [a for a in listed if a['category'] == cat and not a.get('section')], True)
              for cat in ('apps', 'games', 'plugins', 'shells')]
    for s in sections:
        mine = [a for a in listed if a.get('section') == s['id']]
        groups.append(('section', s, None, False))
        groups += [('h3', cat.capitalize(), [a for a in mine if a['category'] == cat], False)
                   for cat in ('apps', 'games', 'plugins', 'shells') if any(a['category'] == cat for a in mine)]
    for level, title, items, always in groups:
        if level == 'section':
            rows.append('<h2 class="section">%s</h2><p>%s. <a href="%s">%s</a></p>'
                        % (e(title['name']), e(title.get('credit', '')), e(title['url']), e(title['url'])))
            continue
        rows.append('<%s>%s</%s>' % (level, title, level))
        if not items and always:
            rows.append('<p class="none">Nothing yet.</p>')
        for a in sorted(items, key=lambda a: a['name'].lower()):
            icon = '<img src="%s" alt="" width="64" height="64">' % e(a['icon']) if a.get('icon') else \
                '<div class="noicon"></div>'
            rows.append('<div class="app">%s<div><a href="%s"><b>%s</b></a> %s%s<br>%s<br><small>by %s, %s</small>'
                        '</div></div>' % (icon, e(a['source']), e(a['name']), e(a['version']),
                                          (' <span class="badge">built from source</span>' if a.get('attested') else '') +
                                          (' <small>(from %s)</small>' % e(a['via']['name'])
                                           if a.get('via') and not a.get('section') else ''),
                                          e(a['summary']), e(a['author']),
                                          e(a['format'] + ', ' + PLATFORM_NAMES.get(a['platform'], a['platform']))))
    problems = [s for s in statuses if s['problems']]
    if problems:
        rows.append('<h2>Problems</h2><ul>')
        for s in problems:
            rows.append('<li><b>%s</b>: %s</li>' % (e(s['repo']), ' '.join(e(p) for p in s['problems'])))
        rows.append('</ul>')
    return '''<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Silverdash360 store</title>
<style>
body{font-family:system-ui,sans-serif;max-width:860px;margin:2em auto;padding:0 1em;color:#222}
.app{display:flex;gap:1em;align-items:center;margin:.8em 0}.noicon{width:64px;height:64px;background:#ddd}
h2.section{margin-top:2em;border-top:2px solid #ccc;padding-top:1em}
.badge{background:#2a7d2a;color:#fff;border-radius:3px;padding:0 .4em;font-size:.8em}.none{color:#777}
img{border-radius:6px}
</style></head><body>
<h1>Silverdash360 store</h1>
<p>Homebrew for Silverdash360, from its developers' GitHub releases. <a href="index.json">index.json</a> is what
Silverdash reads; <a href="status.json">status.json</a> has every registered repository's last check.
Updated %s.</p>
%s
</body></html>
''' % (e(generated), '\n'.join(rows))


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
