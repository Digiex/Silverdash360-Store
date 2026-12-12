"""Reads the INI feeds sources.json names under "feeds" into store entries: today, the ConsoleMods.org lists that
Derf's Xbox 360 Homebrew Store (an Aurora script) installs from. Derf agreed to the store reading them; their host
asks automated requests to say "Aurora" in their User-Agent, so this source's requests send the source's own
"userAgent", and nothing else does.

A list is an INI file of sections, one an app:

    [360sweeper]
    itemTitle=360sweeper
    itemVersion=1.0.1
    itemAuthor=Wojtan
    itemDescription=An open-source port of Minesweeper. Source: https://github.com/XenonWojtan/360sweeper
    dataurl=https://consolemods.org/wiki/images/0/04/360sweeperv1.0.1.7z
    path=360sweeper\\

Its packages are 7z archives, which the store downloads, decodes and checks (store/checks.py, check_7z_package), and
lists with "archive": "7z". The feed names no executable, so the package's is found (default.xex, or the root's only
.xex, or the one named as its folder).

Keys. An app whose description names its GitHub repository ("Source: https://github.com/owner/name") is keyed by that
repository's repoId, as a catalogue's app is: its developer's own registration replaces it, and "Remove my app" takes
it off. Any other app is keyed by its place in the feed, "<host>/<list>/<section>", which is its "id"; its "repoId" is a
negative number made from that key (the first 6 bytes of its SHA-256), so it can never be a GitHub repository's. A
section renamed in the feed is a new app to the store."""
import hashlib
import os
import re
import shutil
import tempfile
import time
import urllib.parse

from . import catalogue
from . import checks
from . import release as rel
from .github import GitHubError

MAX_LIST = 1 << 20
REVALIDATE = 24 * 3600      # A package is asked about again (If-None-Match) once a day, or when its list changes.
DOWNLOADS_PER_RUN = 30      # New packages downloaded in one run; the rest wait for the next.
SOURCE_LINK = re.compile(r'Source:\s*(https?://\S+)', re.I)
GITHUB = re.compile(r'^https://github\.com/([A-Za-z0-9-]{1,39})/([A-Za-z0-9._-]{1,100}?)(?:\.git)?/?$')
NEEDS_GAME = re.compile(r'requires purchased game files', re.I)


def parse(text):
    """An INI list -> ([(section, {key: value})], problems). Keys are lower-case; a section named twice keeps the
    first."""
    sections, problems, seen, current = [], [], set(), None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line[0] in ';#':
            continue
        if line.startswith('[') and line.endswith(']'):
            name = line[1:-1].strip()
            if name.lower() in seen:
                problems.append('The section [%s] is there twice; the first is taken.' % name)
                current = None
            else:
                seen.add(name.lower())
                current = {}
                sections.append((name, current))
            continue
        if current is not None and '=' in line:
            k, v = line.split('=', 1)
            current.setdefault(k.strip().lower(), v.strip())
    return sections, problems


def key_id(key):
    """The negative repoId of an app with no GitHub repository, from its feed key."""
    return -(int.from_bytes(hashlib.sha256(key.encode('utf-8')).digest()[:6], 'big') + 1)


def text_of(value):
    return value.replace('\\n', '\n').strip()


class Unreadable(Exception):
    pass


def fetch_text(api, url, mine, agent):
    """A list's text, through its ETag and the copy kept in mine -> (text, changed). Unreadable when it can't be had."""
    try:
        data, etag = api.fetch(url, MAX_LIST, mine.get('etag'), agent=agent)
    except (GitHubError, ValueError, OSError) as e:
        raise Unreadable('couldn\'t be downloaded (%s)' % e) from None
    if data is None:
        if mine.get('text') is None:
            mine.pop('etag', None)
            raise Unreadable('came back unchanged, but the store has no copy of it')
        return mine['text'], False
    text = data.decode('utf-8', 'replace')
    if '<html' in text[:2000].lower():
        raise Unreadable('came back as a web page, not a list (a CloudFlare challenge?)')
    mine['pendingEtag'] = etag
    return text, True


def lists_of(api, source, seen, agent):
    """The main file's lists that install to a folder of their own -> ([{'id', 'url', 'category'}], problems). A
    list's "type" says where Aurora installs it; sources.json's "types" maps those the store takes to its
    categories."""
    mine = seen.setdefault('main', {})
    try:
        text, _ = fetch_text(api, source['url'], mine, agent)
    except Unreadable as e:
        return mine.get('lists', []), ['The main file %s; its last good copy stays.' % e]
    sections, problems = parse(text)
    lists = []
    for name, item in sections:
        url, kind = item.get('iniurl', ''), item.get('type', '')
        if name.lower() == 'update' or not url:
            continue
        if kind not in source['types']:
            problems.append('The list %s (%s) isn\'t taken: its type, %s, installs %s.'
                            % (name, item.get('name', name), kind or 'none',
                               source.get('skippedTypes', {}).get(kind, 'somewhere the store\'s apps don\'t go')))
            continue
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != 'https' or parts.hostname != urllib.parse.urlsplit(source['url']).hostname:
            problems.append('The list %s isn\'t served by %s.' % (name, urllib.parse.urlsplit(source['url']).hostname))
            continue
        lists.append({'id': name.lower(), 'url': url, 'category': source['types'][kind]})
    mine.update(etag=mine.pop('pendingEtag', mine.get('etag')), text=text, lists=lists)
    return lists, problems


def read(api, source, cache, workdir, log=print, budget=None):
    """-> (candidates, problems), as store/catalogue.py's read. A list that can't be read keeps its last good
    candidates."""
    seen = cache.setdefault('feeds', {}).setdefault(source['id'], {})
    lists = seen.setdefault('lists', {})
    packages = seen.setdefault('packages', {})
    budget = budget if budget is not None else {'downloads': DOWNLOADS_PER_RUN}
    agent = source.get('userAgent')
    host = urllib.parse.urlsplit(source['url']).hostname
    candidates, used_ids, live_urls, all_read = [], set(), set(), True
    wanted, problems = lists_of(api, source, seen, agent)
    for lst in wanted:
        mine = lists.setdefault(lst['id'], {})
        try:
            text, changed = fetch_text(api, lst['url'], mine, agent)
        except Unreadable as e:
            problems.append('The list %s %s; its last good copy stays.' % (lst['id'], e))
            candidates += mine.get('candidates', [])
            all_read = False
            continue
        etag = mine.pop('pendingEtag', mine.get('etag'))
        sections, list_problems = parse(text)
        problems += ['%s: %s' % (lst['id'], p) for p in list_problems]
        got = []
        for section, item in sections:
            try:
                c = candidate(api, source, lst, section, item, packages, workdir, budget, changed, host, used_ids)
            except GitHubError:
                raise
            except Exception as e:  # noqa: BLE001 - one entry's surprise mustn't drop the others
                key = '%s/%s/%s' % (host, lst['id'], section)
                c = {'repoId': key_id(key), 'repo': key, 'catalogueId': '%s/%s' % (lst['id'], section),
                     'entry': None, 'problems': ['The store failed reading it (%s: %s).' % (type(e).__name__, e)]}
            got.append(c)
            if c.get('url'):
                live_urls.add(c.pop('url'))
        retry = any(c.pop('transient', False) for c in got)
        mine.update(etag=None if retry else etag, text=text, candidates=got)
        candidates += got
    for gone in [k for k in lists if k not in {lst['id'] for lst in wanted}]:
        del lists[gone]
    # Forget the packages no list names any more (when every list was read).
    if all_read:
        for url in [u for u in packages if u not in live_urls]:
            del packages[url]
    return candidates, problems


def candidate(api, source, lst, section, item, packages, workdir, budget, changed, host, used_ids):
    key = '%s/%s/%s' % (host, lst['id'], section)
    title = item.get('itemtitle', '').strip()
    out = {'repoId': key_id(key), 'repo': key, 'catalogueId': '%s/%s' % (lst['id'], section), 'entry': None,
           'problems': []}
    problems = out['problems']
    exclude = source.get('exclude', {}).get(out['catalogueId'])
    if exclude:
        problems.append('The store leaves it out: %s.' % exclude)
        return out
    description = text_of(item.get('itemdescription', ''))

    # Keyed by its GitHub repository, when its description names one that exists.
    repo = None
    link = SOURCE_LINK.search(description)
    m = GITHUB.match(link.group(1).rstrip('.,)')) if link else None
    if m:
        try:
            repo, _ = api.get('/repos/%s/%s' % m.groups())
        except GitHubError as e:
            if e.status != 404:
                raise
        if repo and repo['id'] not in used_ids:
            out['repoId'], out['repo'] = repo['id'], repo['full_name']
        else:
            repo = None
    used_ids.add(out['repoId'])

    url = item.get('dataurl', '')
    folder = item.get('path', '')
    if not title:
        problems.append('Its "itemTitle" is missing.')
    if any(k.startswith('dataurlpart') for k in item):
        problems.append('It comes in several parts, which the store\'s packages can\'t.')
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != 'https' or parts.hostname != host or not parts.path.startswith('/wiki/images/'):
        problems.append('Its "dataurl" isn\'t a file on %s.' % host)
    if not url.lower().endswith('.7z'):
        problems.append('Its package isn\'t a 7z archive.')
    folder_name = folder[:-1] if folder.endswith('\\') else folder
    if not folder_name or '\\' in folder_name or '/' in folder_name or ':' in folder_name:
        problems.append('Its "path" (%s) isn\'t a folder of its own: it goes somewhere else on the console.'
                        % (folder or 'none'))
    elif checks.fatx_name_problem(folder_name):
        problems.append('Its "path" %s.' % checks.fatx_name_problem(folder_name))
    if problems:
        return out
    out['url'] = url

    facts = package_facts(api, source, url, folder_name, packages, workdir, budget, changed, repo)
    if facts.get('transient'):
        out['transient'] = True
    problems += facts['problems']
    if problems or not facts.get('sha256'):
        return out

    summary_text = ' '.join(description.split()) or title
    entry = {
        'id': repo['full_name'] if repo else key,
        'repoId': out['repoId'],
        'name': title[:40],
        'version': ' '.join(item.get('itemversion', '').split())[:32] or '-',
        'category': lst['category'],
        'format': 'xex',
        'summary': catalogue.summary_of(summary_text),
        'author': ' '.join(item.get('itemauthor', '').split())[:64] or 'Unknown',
        'source': repo['html_url'] if repo else (link.group(1) if link and link.group(1).startswith('https://')
                                                 else source['page']),
        'install': 'Apps/' + folder_name,
        'launch': facts['launch'],
        'package': {'url': url, 'size': facts['size'], 'unpacked': facts.get('unpacked'), 'sha256': facts['sha256'],
                    'archive': '7z'},
        'attested': bool(facts.get('attested')),
        'via': {'id': source['id'], 'name': source['name'], 'url': source['page']},
    }
    if description and entry['summary'] != summary_text:
        entry['description'] = description[:4000]
    elif '\n' in description:
        entry['description'] = description[:4000]
    if NEEDS_GAME.search(description):
        entry['needs'] = 'Your own copy of the game\'s files'
    out['entry'] = entry
    return out


def package_facts(api, source, url, folder, packages, workdir, budget, changed, repo):
    """The package at url, downloaded and checked, or as found before: {'size', 'sha256', 'unpacked', 'launch',
    'problems'}; 'transient' when it should be asked about again next time."""
    known = packages.get(url)
    fresh = known is not None and not changed and time.time() - known.get('checked', 0) < REVALIDATE \
        and known.get('folder') == folder
    if fresh:
        return dict(known['facts'], problems=list(known['facts']['problems']))
    if budget['downloads'] <= 0:
        if known:
            return dict(known['facts'], problems=list(known['facts']['problems']))
        return {'problems': ['It waits its turn: the store downloads %d new packages a run.' % DOWNLOADS_PER_RUN],
                'transient': True}
    folder_tmp = tempfile.mkdtemp(dir=workdir)
    path = os.path.join(folder_tmp, 'package.7z')
    try:
        try:
            got = api.download_changed(url, path, checks.MAX_UNPACKED,
                                       known.get('etag') if known and known.get('folder') == folder else None,
                                       agent=source.get('userAgent'))
        except ValueError as e:
            facts = {'problems': ['Its package is %s.' % e]}
            packages[url] = {'checked': time.time(), 'folder': folder, 'facts': facts}
            return facts
        except GitHubError as e:
            if e.status not in (404, 410):
                return transient_facts(known, changed, e)
            # Gone: a definite answer, kept for the day, so its list isn't asked about again each run.
            facts = {'problems': ['Its package isn\'t there (%d).' % e.status]}
            packages[url] = {'checked': time.time(), 'folder': folder, 'facts': facts}
            return dict(facts, problems=list(facts['problems']))
        except Exception as e:  # noqa: BLE001 - its host didn't answer: ask again next time
            return transient_facts(known, changed, e)
        if got is None:
            known['checked'] = time.time()
            return dict(known['facts'], problems=list(known['facts']['problems']))
        budget['downloads'] -= 1
        size, sha, etag = got
        info, problems = checks.check_7z_package(path, folder)
        facts = {'size': size, 'sha256': sha, 'problems': problems}
        facts.update(info)
        transient = False
        if not problems and repo:
            verdict = rel.attested(path, repo['full_name'])
            facts['attested'] = bool(verdict)
            transient = verdict is None
        packages[url] = {'checked': time.time(), 'etag': None if transient else etag, 'folder': folder,
                         'facts': facts}
        if transient:
            return dict(facts, transient=True)
        return dict(facts, problems=list(problems))
    finally:
        shutil.rmtree(folder_tmp, ignore_errors=True)


def transient_facts(known, changed, e):
    if known and not changed:
        # Its list is as it was: what was found still describes it.
        return dict(known['facts'], problems=list(known['facts']['problems']), transient=True)
    # Its list changed: the last good listing stays (store/crawl.py) until the package can be checked.
    return {'problems': ['Its package couldn\'t be downloaded (%s); tried again next time.' % e], 'transient': True}
