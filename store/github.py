"""The little of GitHub's REST API the store uses, with the standard library only. Requests send the last answer's
ETag, so an unchanged repository or release costs nothing of the rate limit (GitHub answers 304)."""
import hashlib
import json
import os
import time
import urllib.error
import urllib.request

API = 'https://api.github.com'
AGENT = 'Silverdash360-Store'


class GitHubError(Exception):
    def __init__(self, status, message):
        super().__init__('%s: %s' % (status, message))
        self.status = status


class Api:
    def __init__(self, token=None):
        self.token = token if token is not None else os.environ.get('GITHUB_TOKEN') or os.environ.get('GH_TOKEN')

    def _request(self, url, headers, agent=None):
        # agent: a source's own User-Agent, for its requests only (never GitHub's API).
        h = {'User-Agent': AGENT if agent is None or url.startswith(API) else agent}
        if url.startswith(API):
            h['Accept'] = 'application/vnd.github+json'
            h['X-GitHub-Api-Version'] = '2022-11-28'
            if self.token:
                h['Authorization'] = 'Bearer ' + self.token
        h.update(headers)
        return urllib.request.Request(url, headers=h)

    def get(self, path, etag=None):
        """GET path -> (data, etag); data is None when unchanged since etag. 404 -> GitHubError(404)."""
        headers = {'If-None-Match': etag} if etag else {}
        for attempt in range(4):
            try:
                with urllib.request.urlopen(self._request(API + path, headers), timeout=60) as r:
                    return json.loads(r.read()), r.headers.get('ETag')
            except urllib.error.HTTPError as e:
                if e.code == 304:
                    return None, etag
                body = e.read()[:300].decode('utf-8', 'replace')
                if e.code in (500, 502, 503, 504) and attempt < 3:
                    time.sleep(2 ** attempt)
                    continue
                if e.code == 403 and e.headers.get('X-RateLimit-Remaining') == '0':
                    raise GitHubError(e.code, 'the rate limit is used up') from None
                raise GitHubError(e.code, body) from None
            except urllib.error.URLError as e:
                if attempt < 3:
                    time.sleep(2 ** attempt)
                    continue
                raise GitHubError(0, str(e.reason)) from None

    def fetch(self, url, limit, etag=None, agent=None):
        """Any https file -> (bytes, etag); bytes is None when unchanged since etag."""
        req = self._request(url, {'If-None-Match': etag} if etag else {}, agent)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read(limit + 1)
                if len(data) > limit:
                    raise ValueError('larger than %d KB' % (limit >> 10))
                return data, r.headers.get('ETag')
        except urllib.error.HTTPError as e:
            if e.code == 304:
                return None, etag
            raise GitHubError(e.code, url) from None

    def download(self, url, dest, limit):
        """Saves url (following GitHub's redirect to its file store) to dest -> (size, sha256). Larger than limit ->
        ValueError."""
        req = self._request(url, {'Accept': 'application/octet-stream'})
        h, size = hashlib.sha256(), 0
        with urllib.request.urlopen(req, timeout=120) as r, open(dest, 'wb') as f:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                size += len(chunk)
                if size > limit:
                    raise ValueError('larger than %d MB' % (limit >> 20))
                h.update(chunk)
                f.write(chunk)
        return size, h.hexdigest()

    def download_changed(self, url, dest, limit, etag=None, agent=None):
        """Saves url to dest unless it is unchanged since etag -> (size, sha256, etag), or None when unchanged.
        Larger than limit -> ValueError."""
        req = self._request(url, {'If-None-Match': etag} if etag else {}, agent)
        h, size = hashlib.sha256(), 0
        try:
            with urllib.request.urlopen(req, timeout=120) as r, open(dest, 'wb') as f:
                if r.headers.get('Content-Type', '').startswith('text/html'):
                    raise ValueError('a web page, not a file')
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > limit:
                        raise ValueError('larger than %d MB' % (limit >> 20))
                    h.update(chunk)
                    f.write(chunk)
                return size, h.hexdigest(), r.headers.get('ETag')
        except urllib.error.HTTPError as e:
            if e.code == 304:
                return None
            raise GitHubError(e.code, url) from None

    def read(self, url, limit):
        """An asset's bytes, up to limit (ValueError past it)."""
        req = self._request(url, {'Accept': 'application/octet-stream'})
        with urllib.request.urlopen(req, timeout=60) as r:
            data = r.read(limit + 1)
        if len(data) > limit:
            raise ValueError('larger than %d KB' % (limit >> 10))
        return data
