"""Handles a registration or removal issue:

    python -m store.register add|remove --site site --reply reply.md

The issue's author and body come from the environment (ISSUE_AUTHOR, ISSUE_BODY), never from the command line, as
both are anyone's text. Exit status 0: apps.json changed; 1: refused (reply.md says why); 2: nothing to change.

Registering needs the issue's author to own the repository or to have published its latest release, an account at
least MIN_ACCOUNT_DAYS old, and a latest release that passes every check of the crawler."""
import argparse
import datetime
import os
import re
import sys

from . import checks
from . import crawl
from . import release as rel
from .github import Api, GitHubError

MIN_ACCOUNT_DAYS = 30
REPO = re.compile(r'(?:https?://github\.com/)?([A-Za-z0-9-]{1,39})/([A-Za-z0-9._-]{1,100}?)(?:\.git)?/?$')


def parse_repo(body):
    """The issue form's "Repository" answer -> (owner, name), or None."""
    m = re.search(r'###\s*Repository\s*\n+\s*(\S+)', body or '')
    candidate = m.group(1) if m else (body or '').strip()
    m = REPO.match(candidate.strip().strip('<>`'))
    return (m.group(1), m.group(2)) if m else None


def maintainers(api, latest):
    """The manifest's maintainers, lower-case: accounts its repository says may register or remove it. Only someone
    who can publish the repository's releases can write them, which is what an organisation's repository, whose
    releases its workflow publishes, has to show."""
    name = checks.manifest_name({a['name'] for a in latest.get('assets', [])})
    asset = next((a for a in latest.get('assets', []) if a['name'] == name), None)
    if asset is None:
        return set()
    try:
        m, _ = checks.check_manifest(api.read(asset['browser_download_url'], checks.MAX_MANIFEST),
                                     {a['name'] for a in latest['assets']})
    except Exception:  # noqa: BLE001 - an unreadable manifest names no one
        return set()
    return {x.lower() for x in (m or {}).get('maintainers', [])}


def days_since(stamp):
    t = datetime.datetime.fromisoformat(stamp.replace('Z', '+00:00'))
    return (datetime.datetime.now(datetime.timezone.utc) - t).days


def run(action, author, body, site, api, root=crawl.ROOT):
    """-> (exit status, reply in Markdown)."""
    apps_path = os.path.join(root, 'apps.json')
    registry = crawl.load(apps_path, {'schema': 1, 'apps': []})
    parsed = parse_repo(body)
    if not parsed:
        return 1, 'I couldn\'t read a repository from the issue. Give it as `owner/name` or its GitHub address.'
    owner, name = parsed
    try:
        repo, _ = api.get('/repos/%s/%s' % (owner, name))
    except GitHubError as e:
        if e.status == 404:
            return 1, 'GitHub has no public repository `%s/%s`.' % (owner, name)
        raise
    full = repo['full_name']
    known = next((a for a in registry['apps'] if a['repoId'] == repo['id']), None)

    may = repo['owner']['login'].lower() == author.lower()
    latest = None
    try:
        latest, _ = api.get('/repos/%s/releases/latest' % full)
        may = may or (latest.get('author') or {}).get('login', '').lower() == author.lower() or \
            author.lower() in maintainers(api, latest)
    except GitHubError as e:
        if e.status != 404:
            raise
    if known and known.get('registeredBy', '').lower() == author.lower():
        may = True

    opted = registry.setdefault('optedOut', [])
    if action == 'remove':
        # A catalogue's listing of the repository goes too, and stays off: the developer asked.
        catalogued = sorted({s['via'] for s in crawl.load(os.path.join(site, 'status.json'), {'repos': []})['repos']
                             if s.get('via') and s.get('repoId') == repo['id']})
        if not known and (not catalogued or any(o['repoId'] == repo['id'] for o in opted)):
            return 2, '`%s` isn\'t in the store.' % full
        if not may:
            return 1, ('Only the repository\'s owner, whoever published its latest release, a maintainer its manifest '
                       'names, or whoever registered it can take `%s` off the store.' % full)
        registry['apps'] = [a for a in registry['apps'] if a['repoId'] != repo['id']]
        if not any(o['repoId'] == repo['id'] for o in opted):
            opted.append({'repoId': repo['id'], 'repo': full, 'removedBy': author, 'removed': crawl.now()})
        crawl.save(apps_path, registry)
        also = (' Its listing from %s goes too, and stays off unless you register it again.' % ', '.join(catalogued)
                if catalogued else '')
        return 0, ('`%s` is off the store. It leaves the index the next time the store is built, within minutes.%s'
                   % (full, also))

    if known:
        return 2, ('`%s` is in the store already. New releases are picked up by themselves; nothing else to do.'
                   % full)
    blocked = crawl.Blocklist(crawl.load(os.path.join(root, 'blocklist.json'), {}))
    if blocked.repo(repo['id'], full, repo['owner']['login']) or author.lower() in blocked.users:
        return 1, 'The store\'s owner has taken `%s` off the store.' % full
    if repo.get('private') or repo.get('archived') or repo.get('disabled'):
        return 1, '`%s` must be public, and not archived or disabled.' % full
    if not may:
        return 1, ('Only the repository\'s owner, whoever published its latest release, or a maintainer its manifest '
                   'names (`"maintainers"` in its manifest asset) can register `%s`. (The issue was opened by @%s.)'
                   % (full, author))
    user, _ = api.get('/users/%s' % author)
    if days_since(user['created_at']) < MIN_ACCOUNT_DAYS:
        return 1, ('GitHub accounts can register apps once they are %d days old. Please try again later.'
                   % MIN_ACCOUNT_DAYS)
    if latest is None:
        return 1, ('`%s` has no release yet (drafts and pre-releases don\'t count). Publish one with a '
                   '`silverdash-app.json` (or `app-manifest.json`) asset, as FORMAT.md describes, and reopen this issue.' % full)

    # The same checks the crawler makes, against the apps listed now.
    entry, problems = rel.check(api, repo, latest, {}, os.path.join(site, '..'))
    if entry and not problems:
        reserved = crawl.load(os.path.join(root, 'reserved.json'), {})
        claims = rel.Claims(reserved.get('ids', ()), reserved.get('assemblyPrefixes', ()))
        names, hint = {}, None
        for a in crawl.load(os.path.join(site, 'index.json'), {'apps': []})['apps']:
            claims.take(a, a['repoId'])
            names[a['repoId']] = a['id']
            if a['repoId'] == repo['id']:
                hint = a.get('install')   # a catalogue's listing it replaces: the same folder
        folders = {k[1] for k in claims.owner if k[0] == 'folder' and claims.owner[k] != repo['id']}
        rel.place(entry, repo['name'], folders, hint)
        problems = claims.conflicts(entry, repo['id'], names)
    if problems:
        return 1, ('`%s`\'s latest release, %s, didn\'t pass the store\'s checks:\n\n%s\n\nFix them in a new release '
                   'and reopen this issue.' % (full, latest.get('tag_name'),
                                                   '\n'.join('- ' + p for p in problems)))
    registry['apps'].append({'repoId': repo['id'], 'repo': full, 'registeredBy': author,
                             'registered': crawl.now()})
    registry['optedOut'] = [o for o in opted if o['repoId'] != repo['id']]
    crawl.save(apps_path, registry)
    return 0, ('`%s` is in the store: **%s** %s, in %s. It appears in Silverdash within minutes.\n\n'
               'From now on the store picks up each new release by itself. A release that fails a check leaves the '
               'last good one listed, and the store\'s status page says what failed.'
               % (full, entry['name'], entry['version'], entry['category']))


def main():
    p = argparse.ArgumentParser()
    p.add_argument('action', choices=('add', 'remove'))
    p.add_argument('--site', default='site')
    p.add_argument('--reply', required=True)
    a = p.parse_args()
    try:
        status, reply = run(a.action, os.environ['ISSUE_AUTHOR'], os.environ.get('ISSUE_BODY', ''), a.site, Api())
    except GitHubError as e:
        status, reply = 1, 'GitHub didn\'t answer the store (%s). Please reopen the issue later.' % e
    except Exception as e:  # noqa: BLE001 - the issue gets an answer whatever happened
        status, reply = 1, 'The store failed handling this (%s: %s). Please reopen the issue later.' % (
            type(e).__name__, e)
    with open(a.reply, 'w', encoding='utf-8', newline='\n') as f:
        f.write(reply + '\n')
    print(reply)
    return status


if __name__ == '__main__':
    sys.exit(main())
