"""A GitHub of a few repositories, in memory, answering as store.github.Api does."""
import hashlib
import io
import json
import lzma
import struct
import zipfile
import zlib

from store.github import GitHubError

PNG_128 = b'\x89PNG\r\n\x1a\n' + b'\x00\x00\x00\x0dIHDR' + (128).to_bytes(4, 'big') * 2 + b'\x08\x06\x00\x00\x00' + \
    b'\x00' * 32


def zip_of(files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return b.getvalue()


def xex_package():
    return zip_of({'default.xex': b'XEX2' + b'\x00' * 60, 'Data/readme.txt': b'hi'})


def plugin_package(pid='starfall', version='1.0.0', assembly='Someone.Starfall'):
    meta = {'id': pid, 'name': pid, 'version': version, 'api': 1, 'assembly': assembly}
    return zip_of({'%s/plugin.json' % pid: json.dumps(meta), '%s/plugin.dll' % pid: b'MZ' + b'\x00' * 60,
                   '%s/Assets/icon.png' % pid: PNG_128})


def shell_package(sid='glass'):
    return zip_of({'%s.dll' % sid: b'MZ' + b'\x00' * 60})


class FakeGitHub:
    def __init__(self):
        self.repos = {}        # id -> repo
        self.releases = {}     # repo id -> latest release
        self.files = {}        # url -> bytes
        self.users = {}        # login -> user
        self.calls = []
        self.downloads = []
        self.agents = []       # (url, User-Agent) of every fetch and download
        self.next_id = 1000

    def add_repo(self, full_name, repo_id=None):
        owner, name = full_name.split('/')
        repo_id = repo_id or self.new_id()
        self.repos[repo_id] = {'id': repo_id, 'full_name': full_name, 'name': name, 'private': False,
                               'archived': False, 'disabled': False, 'fork': False,
                               'html_url': 'https://github.com/' + full_name,
                               'owner': {'login': owner, 'id': self.new_id()}}
        self.users.setdefault(owner, {'login': owner, 'created_at': '2020-01-01T00:00:00Z'})
        return repo_id

    def new_id(self):
        self.next_id += 1
        return self.next_id

    def release(self, repo_id, tag, manifest, assets, author=None):
        """Publishes a release with silverdash-app.json (manifest, a dict, or bytes) and assets (name -> bytes)."""
        repo = self.repos[repo_id]
        rid = self.new_id()
        base = 'https://github.com/%s/releases/download/%s/' % (repo['full_name'], tag)
        files = dict(assets)
        if manifest is not None:
            files['silverdash-app.json'] = manifest if isinstance(manifest, bytes) else json.dumps(manifest).encode()
        rel = {'id': rid, 'tag_name': tag, 'html_url': repo['html_url'] + '/releases/tag/' + tag,
               'published_at': '2026-12-12T18:00:00Z', 'author': {'login': author or repo['owner']['login']},
               'assets': []}
        for name, data in files.items():
            url = base + name
            self.files[url] = data
            rel['assets'].append({'id': self.new_id(), 'name': name, 'size': len(data), 'state': 'uploaded',
                                  'updated_at': '2026-12-12T18:00:00Z', 'browser_download_url': url})
        self.releases[repo_id] = rel
        return rel

    # The Api's methods.
    def get(self, path, etag=None):
        self.calls.append(path)
        data = self._answer(path)
        tag = '"%s"' % hashlib.sha1(json.dumps(data, sort_keys=True).encode()).hexdigest()
        if etag == tag:
            return None, etag
        return json.loads(json.dumps(data)), tag

    def _answer(self, path):
        parts = path.strip('/').split('/')
        by_name = {r['full_name'].lower(): r for r in self.repos.values()}
        if parts[0] == 'repositories':
            repo = self.repos.get(int(parts[1]))
        elif parts[0] == 'repos':
            repo = by_name.get(('%s/%s' % (parts[1], parts[2])).lower())
        elif parts[0] == 'users':
            if parts[1] in self.users:
                return self.users[parts[1]]
            raise GitHubError(404, 'no user')
        else:
            raise GitHubError(404, 'unknown')
        if repo is None:
            raise GitHubError(404, 'not found')
        if parts[-2:] == ['releases', 'latest']:
            if repo['id'] not in self.releases:
                raise GitHubError(404, 'no release')
            return self.releases[repo['id']]
        return repo

    def fetch(self, url, limit, etag=None, agent=None):
        self.calls.append(url)
        self.agents.append((url, agent))
        if url not in self.files:
            raise GitHubError(404, url)
        data = self.files[url]
        tag = '"%s"' % hashlib.sha1(data).hexdigest()
        return (None, etag) if etag == tag else (data, tag)

    def read(self, url, limit):
        data = self.files[url]
        if len(data) > limit:
            raise ValueError('larger than %d KB' % (limit >> 10))
        return data

    def download(self, url, dest, limit):
        self.downloads.append(url)
        data = self.files[url]
        if len(data) > limit:
            raise ValueError('too large')
        with open(dest, 'wb') as f:
            f.write(data)
        return len(data), hashlib.sha256(data).hexdigest()


    def download_changed(self, url, dest, limit, etag=None, agent=None):
        self.agents.append((url, agent))
        if url not in self.files:
            raise GitHubError(404, url)
        data = self.files[url]
        tag = '"%s"' % hashlib.sha1(data).hexdigest()
        if etag == tag:
            return None
        self.downloads.append(url)
        if len(data) > limit:
            raise ValueError('too large')
        with open(dest, 'wb') as f:
            f.write(data)
        return len(data), hashlib.sha256(data).hexdigest(), tag


def _number(v):
    return bytes([v]) if v < 0x80 else b'\xff' + struct.pack('<Q', v)


def _bits(flags):
    out = bytearray((len(flags) + 7) // 8)
    for i, f in enumerate(flags):
        if f:
            out[i // 8] |= 0x80 >> (i % 8)
    return bytes(out)


def sevenzip_of(files, dirs=(), coder='lzma2', hidden=False):
    """A 7z archive of files (name -> bytes, "/" in names) and empty folders, in one solid LZMA2 (or Copy) folder.
    hidden: the folder's data belongs to no file, as a bomb's might."""
    names = list(files)
    data = b''.join(files[n] for n in names)
    if coder == 'copy':
        packed, cid, props = data, b'\x00', b''
    else:
        filt = {'id': lzma.FILTER_LZMA2, 'dict_size': 1 << 20}
        packed = lzma.compress(data, format=lzma.FORMAT_RAW, filters=[filt])
        cid, props = b'\x21', lzma._encode_filter_properties(filt)  # noqa: SLF001
    h = bytearray(b'\x01\x04')                               # Header, MainStreamsInfo
    h += b'\x06' + _number(0) + _number(1) + b'\x09' + _number(len(packed)) + b'\x00'
    h += b'\x07\x0b' + _number(1) + b'\x00' + _number(1)
    h += bytes([len(cid) | (0x20 if props else 0)]) + cid + ((_number(len(props)) + props) if props else b'')
    h += b'\x0c' + _number(len(data)) + b'\x00'
    if hidden:
        h += b'\x08\x0d' + _number(0) + b'\x00'
        names = []
    else:
        h += b'\x08\x0d' + _number(len(names)) + b'\x09' + b''.join(_number(len(files[n])) for n in names[:-1])
        h += b'\x0a\x01' + b''.join(struct.pack('<I', zlib.crc32(files[n])) for n in names) + b'\x00'
    h += b'\x00'                                               # end of MainStreamsInfo
    every = names + list(dirs)
    h += b'\x05' + _number(len(every))
    if dirs:
        empty = _bits([False] * len(names) + [True] * len(dirs))
        h += b'\x0e' + _number(len(empty)) + empty
    blob = b'\x00' + ''.join(n.replace('/', '\\') + '\x00' for n in every).encode('utf-16-le')
    h += b'\x11' + _number(len(blob)) + blob + b'\x00'
    h += b'\x00'
    h = bytes(h)
    tail = struct.pack('<QQI', len(packed), len(h), zlib.crc32(h))
    return b'7z\xbc\xaf\x27\x1c\x00\x04' + struct.pack('<I', zlib.crc32(tail)) + tail + packed + h


FEED_HOST = 'https://mods.example'
FEED_MAIN = FEED_HOST + '/wiki/images/0/00/Repo.ini'
FEED_AGENT = 'TestStore (Aurora-compatible)'


def feed_list(gh, name, items):
    """A list's INI at its address: items are (section, {key: value}), and a key 'package' is put at dataurl."""
    lines = []
    for section, item in items:
        lines.append('[%s]' % section)
        item = dict(item)
        if 'package' in item:
            url = item.pop('dataurl', FEED_HOST + '/wiki/images/1/11/%s.7z' % section)
            gh.files[url] = item.pop('package')
            item['dataurl'] = url
        lines += ['%s=%s' % kv for kv in item.items()]
        lines.append('')
    url = FEED_HOST + '/wiki/images/2/22/Repo_%s.ini' % name
    gh.files[url] = '\n'.join(lines).encode()
    return url


def feed_main(gh, lists):
    """The main INI naming lists: (section, url, type)."""
    lines = ['[update]', 'repourl=' + FEED_MAIN, '']
    for section, url, kind in lists:
        lines += ['[%s]' % section, 'name=[Mods] %s' % section, 'iniurl=' + url, 'type=' + kind, '']
    gh.files[FEED_MAIN] = '\n'.join(lines).encode()


def manifest(name='Starfall', category='games', fmt='plugin', package='app.zip', version='1.0.0', **more):
    m = {'schema': 1, 'name': name, 'version': version, 'category': category, 'format': fmt, 'package': package,
         'summary': 'A summary.'}
    m.update(more)
    return m


CATALOGUE_URL = 'https://catalogue.example/catalogue.json'


def catalogue_app(gh, cid, source, package, version='1.0.0.0', launch='default.xex', category='ports', **more):
    """A catalogue entry for package, which goes on source's releases."""
    url = 'https://github.com/%s/releases/download/v%s/%s-%s.zip' % (source, version, cid, version)
    gh.files[url] = package
    app = {'id': cid, 'name': cid.capitalize(), 'author': 'Someone', 'category': category,
           'sentence': 'A port of a game, played with your own copy of it.', 'needs': 'Your game files',
           'changes': 'Faster.', 'source': 'https://github.com/' + source, 'license': 'MIT',
           'screenshot': 'shots/%s.png' % cid, 'launch': launch, 'version': version,
           'package': {'url': url, 'size': len(package), 'sha256': hashlib.sha256(package).hexdigest()}}
    app.update(more)
    return app


def publish_catalogue(gh, apps, serial=1):
    gh.files[CATALOGUE_URL] = json.dumps({'format': 1, 'serial': serial, 'apps': apps}).encode()
