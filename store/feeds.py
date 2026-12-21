"""Reads the INI feeds sources.json names under "feeds" into store entries: today, the ConsoleMods.org lists that
Derf's Xbox 360 Homebrew Store (an Aurora script) installs from. Derf agreed to the store reading them; their host
asks automated requests to say "Aurora" in their User-Agent, so this source's requests send the source's own
"userAgent", and nothing else does.

The main file names the lists, each with a "type" saying where Aurora installs its items. A list is an INI file of
sections, one an item:

    [360sweeper]
    itemTitle=360sweeper
    itemVersion=1.0.1
    itemAuthor=Wojtan
    itemDescription=An open-source port of Minesweeper. Source: https://github.com/XenonWojtan/360sweeper
    dataurl=https://consolemods.org/wiki/images/0/04/360sweeperv1.0.1.7z
    path=360sweeper\\

The store lists each item as the feed gives it, in the "files" format, without downloading its package: no hash, size
or executable is known, and Silverdash places the files where the item's type and path say (FORMAT.md, "Feeds").
Only the lists themselves are downloaded, through their ETags.

Keys. An item whose description names its GitHub repository ("Source: https://github.com/owner/name") is keyed by
that repository's repoId, as a catalogue's app is: its developer's own registration replaces it, and "Remove my app"
takes it off. Any other item is keyed by its place in the feed, "<host>/<list>/<section>", which is its "id"; its
"repoId" is a negative number made from that key (the first 6 bytes of its SHA-256), so it can never be a GitHub
repository's. A section renamed in the feed is a new item to the store."""
import hashlib
import re
import urllib.parse

from . import catalogue
from .github import GitHubError

MAX_LIST = 1 << 20
SOURCE_LINK = re.compile(r'Source:\s*(https?://\S+)', re.I)
GITHUB = re.compile(r'^https://github\.com/([A-Za-z0-9-]{1,39})/([A-Za-z0-9._-]{1,100}?)(?:\.git)?/?$')
NEEDS_GAME = re.compile(r'requires purchased game files', re.I)
# Aurora types whose items go in a folder of their own, which Silverdash puts under Apps.
FOLDER_TYPES = ('App', 'Homebrew', 'Emulator', 'Game')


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
    """The main file's lists -> ([{'id', 'url', 'category', 'type'}], problems). A list's "type" says where Aurora
    installs it; sources.json's "types" maps it to one of the store's categories."""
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
            problems.append('The list %s (%s) isn\'t taken: the store doesn\'t know its type, %s.'
                            % (name, item.get('name', name), kind or 'none'))
            continue
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != 'https' or parts.hostname != urllib.parse.urlsplit(source['url']).hostname:
            problems.append('The list %s isn\'t served by %s.' % (name, urllib.parse.urlsplit(source['url']).hostname))
            continue
        lists.append({'id': name.lower(), 'url': url, 'category': source['types'][kind], 'type': kind})
    mine.update(etag=mine.pop('pendingEtag', mine.get('etag')), text=text, lists=lists)
    return lists, problems


def read(api, source, cache, workdir=None, log=print):
    """-> (candidates, problems), as store/catalogue.py's read. A list that can't be read keeps its last good
    candidates."""
    seen = cache.setdefault('feeds', {}).setdefault(source['id'], {})
    seen.pop('packages', None)      # what an earlier store, which downloaded packages, kept
    lists = seen.setdefault('lists', {})
    agent = source.get('userAgent')
    host = urllib.parse.urlsplit(source['url']).hostname
    candidates, used_ids = [], set()
    wanted, problems = lists_of(api, source, seen, agent)
    for lst in wanted:
        mine = lists.setdefault(lst['id'], {})
        try:
            text, _ = fetch_text(api, lst['url'], mine, agent)
        except Unreadable as e:
            problems.append('The list %s %s; its last good copy stays.' % (lst['id'], e))
            candidates += mine.get('candidates', [])
            continue
        etag = mine.pop('pendingEtag', mine.get('etag'))
        sections, list_problems = parse(text)
        problems += ['%s: %s' % (lst['id'], p) for p in list_problems]
        got = []
        for section, item in sections:
            try:
                c = candidate(api, source, lst, section, item, host, used_ids)
            except GitHubError:
                raise
            except Exception as e:  # noqa: BLE001 - one entry's surprise mustn't drop the others
                key = '%s/%s/%s' % (host, lst['id'], section)
                c = {'repoId': key_id(key), 'repo': key, 'catalogueId': '%s/%s' % (lst['id'], section),
                     'entry': None, 'problems': ['The store failed reading it (%s: %s).' % (type(e).__name__, e)]}
            got.append(c)
        mine.update(etag=etag, text=text, candidates=got)
        candidates += got
    for gone in [k for k in lists if k not in {lst['id'] for lst in wanted}]:
        del lists[gone]
    return candidates, problems


def part(url, path, host, agent):
    """A file to fetch -> ({'url', 'path', 'archive'?, 'userAgent'?}, problem or None)."""
    u = urllib.parse.urlsplit(url)
    if u.scheme != 'https' or not u.hostname:
        return None, 'Its file address (%s) isn\'t an https address.' % (url[:80] or 'none')
    if '/wiki/File:' in u.path or u.path.rstrip('/').endswith(('.html', '.php')):
        return None, 'Its file address (%s) is a web page, not a file.' % url[:80]
    if not path.strip():
        return None, 'It names no path for %s.' % url[:80]
    out = {'url': url, 'path': path.strip()}
    if u.path.lower().endswith('.7z'):
        out['archive'] = '7z'
    if agent and u.hostname == host:
        out['userAgent'] = agent
    return out, None


def candidate(api, source, lst, section, item, host, used_ids):
    key = '%s/%s/%s' % (host, lst['id'], section)
    title = item.get('itemtitle', '').strip()
    out = {'repoId': key_id(key), 'repo': key, 'catalogueId': '%s/%s' % (lst['id'], section), 'entry': None,
           'problems': []}
    problems = out['problems']
    exclude = source.get('exclude', {}).get(out['catalogueId'])
    if exclude:
        problems.append('The store leaves it out: %s.' % exclude)
        out['final'] = True   # no last good copy kept: it's off on purpose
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

    if not title:
        problems.append('Its "itemTitle" is missing.')
    # The files: dataurl to path, then dataurlpart2, part2path... in order (a part without a path goes to path).
    agent = source.get('userAgent')
    path = item.get('path', '')
    files = []
    first, problem = part(item.get('dataurl', ''), path, host, agent)
    if problem:
        problems.append(problem)
    else:
        files.append(first)
    n = 2
    while 'dataurlpart%d' % n in item:
        p, problem = part(item['dataurlpart%d' % n], item.get('part%dpath' % n, path), host, agent)
        if problem:
            problems.append(problem)
        else:
            files.append(p)
        n += 1
    if problems:
        return out

    folder = path.strip().rstrip('\\')
    summary_text = ' '.join(description.split()) or title
    entry = {
        'id': repo['full_name'] if repo else key,
        'repoId': out['repoId'],
        'name': title[:40],
        'version': ' '.join(item.get('itemversion', '').split())[:32] or '-',
        'category': lst['category'],
        'format': 'files',
        'platform': 'xbox360',
        'summary': catalogue.summary_of(summary_text),
        'author': ' '.join(item.get('itemauthor', '').split())[:64] or 'Unknown',
        'source': repo['html_url'] if repo else (link.group(1) if link and link.group(1).startswith('https://')
                                                 else source['page']),
        'target': {'type': lst['type'], 'path': path.strip()},
        'package': files[0],
        'attested': False,
        'via': {'id': source['id'], 'name': source['name'], 'url': source['page']},
    }
    if len(files) > 1:
        entry['parts'] = files[1:]
    if lst['type'] in FOLDER_TYPES and folder and len(files) == 1 and \
            not any(c in folder for c in '\\/:'):
        entry['install'] = 'Apps/' + folder
    if item.get('itemsize', '').strip():
        entry['sizeText'] = ' '.join(item['itemsize'].split())[:16]
    if description and (entry['summary'] != summary_text or '\n' in description):
        entry['description'] = description[:4000]
    if NEEDS_GAME.search(description):
        entry['needs'] = 'Your own copy of the game\'s files'
    out['entry'] = entry
    return out
