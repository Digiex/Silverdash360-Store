import hashlib
import json
import os
import shutil
import tempfile
import unittest

from store import checks, crawl, register
from store import release as rel
from tests import fake
from tests.fake import FakeGitHub, manifest


class Folder(unittest.TestCase):
    """A store checkout (apps.json and the rest) and its site, in a temporary folder."""

    def setUp(self):
        # No real attestation check: gh would ask GitHub.
        self.attested, rel.attested = rel.attested, lambda path, repo: False
        self.root = tempfile.mkdtemp()
        self.site = os.path.join(self.root, 'site')
        os.makedirs(self.site)
        self.gh = FakeGitHub()
        self.registered = []
        self.write('blocklist.json', {})
        self.write('reserved.json', {})
        self.write_apps()

    def tearDown(self):
        rel.attested = self.attested
        shutil.rmtree(self.root, ignore_errors=True)

    def site_bytes(self, *names):
        out = {}
        for n in names:
            with open(os.path.join(self.site, n), 'rb') as f:
                out[n] = f.read()
        return out

    def write(self, name, data):
        with open(os.path.join(self.root, name), 'w', encoding='utf-8') as f:
            json.dump(data, f)

    def write_apps(self):
        self.write('apps.json', {'schema': 1, 'apps': self.registered})

    def register(self, repo_id):
        self.registered.append({'repoId': repo_id, 'repo': self.gh.repos[repo_id]['full_name']})
        self.write_apps()

    def crawl(self, **kw):
        return crawl.crawl(self.site, self.gh, log=lambda *_: None, root=self.root, **kw)

    def site_file(self, name):
        with open(os.path.join(self.site, name), encoding='utf-8') as f:
            return json.load(f)


class ManifestTests(unittest.TestCase):
    def test_good(self):
        m, problems = checks.check_manifest(json.dumps(manifest(icon='i.png')).encode(), {'app.zip': 1, 'i.png': 1})
        self.assertEqual(problems, [])
        self.assertEqual((m['category'], m['format'], m['icon']), ('games', 'plugin', 'i.png'))

    def test_category_takes_its_formats(self):
        for cat, fmt, ok in (('apps', 'xex', True), ('games', 'plugin', True), ('plugins', 'xex', False),
                             ('shells', 'plugin', False), ('shells', 'shell', True), ('tools', 'xex', False)):
            _, problems = checks.check_manifest(json.dumps(manifest(category=cat, fmt=fmt)).encode(), {'app.zip': 1})
            self.assertEqual(problems == [], ok, (cat, fmt, problems))

    def test_assets_are_the_release_own(self):
        m = manifest(package='other.zip', screenshots=['a.png', 'https://example.com/b.png'])
        _, problems = checks.check_manifest(json.dumps(m).encode(), {'a.png': 1})
        self.assertEqual(len(problems), 2, problems)

    def test_not_json(self):
        _, problems = checks.check_manifest(b'{nope', {})
        self.assertIn('valid JSON', problems[0])

    def test_lengths_and_lines(self):
        m = manifest(name='x' * 41, summary='two\nlines', homepage='http://example.com')
        _, problems = checks.check_manifest(json.dumps(m).encode(), {'app.zip': 1})
        self.assertEqual(len(problems), 3, problems)


class PackageTests(unittest.TestCase):
    def check(self, data, fmt, version='1.0.0'):
        with tempfile.NamedTemporaryFile(suffix='.zip', delete=False) as f:
            f.write(data)
        try:
            return checks.check_package(f.name, fmt, version)
        finally:
            os.unlink(f.name)

    def test_xex(self):
        info, problems = self.check(fake.xex_package(), 'xex')
        self.assertEqual(problems, [])
        self.assertGreater(info['unpacked'], 0)

    def test_xex_in_a_folder(self):
        _, problems = self.check(fake.zip_of({'MyApp/default.xex': b'XEX2', 'MyApp/a.dll': b'MZ'}), 'xex')
        self.assertEqual(problems, [])

    def test_xex_needs_its_executable(self):
        _, problems = self.check(fake.zip_of({'game.xex': b'XEX2'}), 'xex')
        self.assertIn('default.xex', problems[0])
        _, problems = self.check(fake.zip_of({'default.xex': b'ELF.'}), 'xex')
        self.assertIn('XEX2', problems[0])

    def test_paths_stay_inside(self):
        _, problems = self.check(fake.zip_of({'../evil.xex': b'XEX2'}), 'xex')
        self.assertIn('outside', problems[0])

    def test_console_names(self):
        _, problems = self.check(fake.zip_of({'default.xex': b'XEX2', 'a' * 43 + '.dll': b'MZ',
                                              'what?.txt': b''}), 'xex')
        self.assertEqual(len(problems), 2, problems)

    def test_plugin(self):
        info, problems = self.check(fake.plugin_package(), 'plugin')
        self.assertEqual(problems, [])
        self.assertEqual((info['pluginId'], info['assembly']), ('starfall', 'Someone.Starfall'))

    def test_plugin_version_and_assembly(self):
        _, problems = self.check(fake.plugin_package(version='0.9'), 'plugin')
        self.assertIn('differs', problems[0])
        _, problems = self.check(fake.zip_of({'plugin.json': json.dumps({'id': 'x', 'version': '1.0.0', 'api': 1}),
                                              'plugin.dll': b'MZ'}), 'plugin')
        self.assertIn('assembly', problems[0])

    def test_shell(self):
        info, problems = self.check(fake.shell_package('glass'), 'shell')
        self.assertEqual((problems, info.get('shellId')), ([], 'glass'))
        _, problems = self.check(fake.zip_of({'glass.dll': b'MZ', 'extra.txt': b''}), 'shell')
        self.assertIn('one assembly', problems[0])
        _, problems = self.check(fake.zip_of({'Glass.dll': b'MZ'}), 'shell')
        self.assertIn('lower-case', problems[0])

    def test_not_a_zip(self):
        _, problems = self.check(b'not a zip', 'xex')
        self.assertIn('zip', problems[0])


class PictureTests(unittest.TestCase):
    def test_icon(self):
        self.assertIsNone(checks.picture_problem(fake.PNG_128, 'The icon', True, 1 << 20, True))
        tall = fake.PNG_128[:16] + (128).to_bytes(4, 'big') + (64).to_bytes(4, 'big') + fake.PNG_128[24:]
        self.assertIn('square', checks.picture_problem(tall, 'The icon', True, 1 << 20, True))
        self.assertIn('PNG', checks.picture_problem(b'\xff\xd8\xff\xe0', 'The icon', True, 1 << 20, True))
        self.assertIsNone(checks.picture_problem(b'\xff\xd8\xff\xe0', 'A shot', False, 1 << 20))


class CrawlTests(Folder):
    def publish(self, full_name, m, package, extra=None, tag='v1.0.0'):
        repo_id = next((i for i, r in self.gh.repos.items() if r['full_name'] == full_name), None) or \
            self.gh.add_repo(full_name)
        assets = {m['package']: package}
        assets.update(extra or {})
        self.gh.release(repo_id, tag, m, assets)
        return repo_id

    def test_lists_a_good_release(self):
        r = self.publish('someone/starfall', manifest(icon='icon.png'), fake.plugin_package(),
                         {'icon.png': fake.PNG_128})
        self.register(r)
        listed, statuses = self.crawl()
        self.assertEqual(statuses[0]['problems'], [])
        a = listed[0]
        self.assertEqual((a['id'], a['install'], a['pluginId']), ('someone/starfall', 'Plugins/starfall', 'starfall'))
        self.assertEqual(len(a['package']['sha256']), 64)
        self.assertTrue(a['icon'].endswith('/icon.png'))
        self.assertTrue(os.path.exists(os.path.join(self.site, 'index.html')))

    def test_xex_folders_are_unique_and_kept(self):
        a = self.publish('alice/Emu', manifest(category='apps', fmt='xex'), fake.xex_package())
        b = self.publish('bob/emu', manifest(category='apps', fmt='xex'), fake.xex_package())
        self.register(a)
        self.register(b)
        listed, _ = self.crawl()
        self.assertEqual([x['install'] for x in listed], ['Apps/Emu', 'Apps/emu-2'])
        self.publish('bob/emu', manifest(category='apps', fmt='xex', version='1.1'), fake.xex_package(), tag='v1.1')
        listed, _ = self.crawl()
        self.assertEqual(listed[1]['install'], 'Apps/emu-2')

    def test_names_first_come(self):
        a = self.publish('alice/stars', manifest(), fake.plugin_package('stars', assembly='Alice.Stars'))
        b = self.publish('bob/stars', manifest(), fake.plugin_package('stars', assembly='Bob.Stars'))
        c = self.publish('carol/hub', manifest(category='shells', fmt='shell'), fake.shell_package('hub'))
        d = self.publish('dave/sys', manifest(), fake.plugin_package('sys', assembly='System.Fun'))
        for r in (a, b, c, d):
            self.register(r)
        listed, statuses = self.crawl()
        self.assertEqual([x['id'] for x in listed], ['alice/stars'])
        self.assertIn('belongs to alice/stars', statuses[1]['problems'][0])
        self.assertIn('Silverdash\'s own', statuses[2]['problems'][0])
        self.assertIn('starts with', statuses[3]['problems'][0])

    def test_a_bad_release_keeps_the_last_good(self):
        r = self.publish('someone/starfall', manifest(), fake.plugin_package())
        self.register(r)
        self.crawl()
        self.publish('someone/starfall', manifest(version='2.0'), fake.plugin_package(version='1.9'), tag='v2.0')
        listed, statuses = self.crawl()
        self.assertEqual(listed[0]['version'], '1.0.0')
        self.assertIn('differs', statuses[0]['problems'][0])
        self.assertIn('listedRelease', statuses[0])
        self.publish('someone/starfall', manifest(version='2.1'), fake.plugin_package(version='2.1'), tag='v2.1')
        listed, statuses = self.crawl()
        self.assertEqual((listed[0]['version'], statuses[0]['problems']), ('2.1', []))

    def test_no_manifest_isnt_listed(self):
        r = self.gh.add_repo('someone/thing')
        self.gh.release(r, 'v1', None, {'thing.zip': fake.xex_package()})
        self.register(r)
        listed, statuses = self.crawl()
        self.assertEqual(listed, [])
        self.assertIn('silverdash-app.json', statuses[0]['problems'][0])

    def test_blocklist(self):
        r = self.publish('someone/starfall', manifest(), fake.plugin_package())
        self.register(r)
        self.assertEqual(len(self.crawl()[0]), 1)
        self.write('blocklist.json', {'repos': ['Someone/Starfall']})
        listed, statuses = self.crawl()
        self.assertEqual(listed, [])
        self.assertIn('owner', statuses[0]['problems'][0])

    def test_renamed_repository_stays_the_same_app(self):
        r = self.publish('someone/starfall', manifest(), fake.plugin_package())
        self.register(r)
        self.crawl()
        self.gh.repos[r]['full_name'] = 'someone/starfall2'
        self.gh.repos[r]['html_url'] = 'https://github.com/someone/starfall2'
        listed, _ = self.crawl()
        self.assertEqual((listed[0]['id'], listed[0]['repoId']), ('someone/starfall2', r))

    def test_unchanged_runs_change_nothing(self):
        r = self.publish('someone/starfall', manifest(), fake.plugin_package())
        self.register(r)
        self.crawl()
        before = self.site_bytes('index.json', 'status.json')
        downloads = len(self.gh.downloads)
        self.crawl()
        after = self.site_bytes('index.json', 'status.json')
        self.assertEqual(before, after)
        self.assertEqual(len(self.gh.downloads), downloads)

    def test_gone_repository_is_delisted(self):
        r = self.publish('someone/starfall', manifest(), fake.plugin_package())
        self.register(r)
        self.crawl()
        del self.gh.repos[r]
        listed, statuses = self.crawl()
        self.assertEqual(listed, [])
        self.assertIn('gone', statuses[0]['problems'][0])

    def test_a_broken_package_stops_only_its_app(self):
        good = self.publish('alice/good', manifest(), fake.plugin_package('good', assembly='Alice.Good'))
        data = bytearray(fake.plugin_package('bad', assembly='Bob.Bad'))
        # Spoil plugin.json's compressed bytes (deflate) past its local header.
        start = data.index(b'bad/plugin.json') + len(b'bad/plugin.json')
        for i in range(start, start + 12):
            data[i] ^= 0xFF
        bad = self.publish('bob/bad', manifest(), bytes(data))
        self.register(bad)
        self.register(good)
        listed, statuses = self.crawl()
        self.assertEqual([a['id'] for a in listed], ['alice/good'])
        self.assertTrue(statuses[0]['problems'])

    def test_a_surprise_keeps_the_last_good(self):
        r = self.publish('someone/starfall', manifest(), fake.plugin_package())
        self.register(r)
        self.crawl()
        self.publish('someone/starfall', manifest(version='2.0'), fake.plugin_package(version='2.0'), tag='v2.0')
        real, rel.check = rel.check, lambda *a: 1 / 0
        try:
            listed, statuses = self.crawl()
        finally:
            rel.check = real
        self.assertEqual(listed[0]['version'], '1.0.0')
        self.assertIn('ZeroDivisionError', statuses[0]['problems'][0])

    def test_a_failed_download_is_tried_again(self):
        r = self.publish('someone/starfall', manifest(), fake.plugin_package())
        self.register(r)
        real = self.gh.download
        def fails(*a):
            raise OSError('connection reset')
        self.gh.download = fails
        listed, statuses = self.crawl()
        self.assertEqual(listed, [])
        self.assertIn('tried again', statuses[0]['problems'][0])
        self.gh.download = real
        listed, statuses = self.crawl()
        self.assertEqual((len(listed), statuses[0]['problems']), (1, []))

    def test_an_asset_replaced_in_the_same_release(self):
        r = self.publish('someone/starfall', manifest(), fake.plugin_package())
        self.register(r)
        first = self.crawl()[0][0]['package']['sha256']
        release = self.gh.releases[r]
        package = next(a for a in release['assets'] if a['name'] == 'app.zip')
        data = fake.plugin_package(assembly='Someone.Starfall2')
        self.gh.files[package['browser_download_url']] = data
        package.update(id=self.gh.new_id(), size=len(data), updated_at='2026-12-13T09:00:00Z')
        listed, _ = self.crawl()
        self.assertNotEqual(listed[0]['package']['sha256'], first)
        self.assertEqual(listed[0]['assembly'], 'Someone.Starfall2')
        # Replaced with one that fails: not listed, as the old hash would be refused by every console.
        package.update(id=self.gh.new_id(), updated_at='2026-12-13T10:00:00Z')
        self.gh.files[package['browser_download_url']] = b'not a zip'
        listed, statuses = self.crawl()
        self.assertEqual(listed, [])
        self.assertIn('zip', statuses[0]['problems'][0])


class RegisterTests(Folder):
    BODY = '### Repository\n\n%s\n\n### The store\'s rules\n\n- [X] I may distribute'

    def setUp(self):
        super().setUp()
        self.repo = self.gh.add_repo('someone/starfall')
        self.gh.release(self.repo, 'v1.0.0', manifest(), {'app.zip': fake.plugin_package()})

    def run_it(self, action, author, repo='someone/starfall'):
        return register.run(action, author, self.BODY % repo, self.site, self.gh, root=self.root)

    def registry(self):
        with open(os.path.join(self.root, 'apps.json')) as f:
            return json.load(f)['apps']

    def test_owner_registers(self):
        status, reply = self.run_it('add', 'someone')
        self.assertEqual(status, 0, reply)
        self.assertEqual(self.registry()[0]['repoId'], self.repo)
        status, reply = self.run_it('add', 'someone', 'https://github.com/Someone/starfall')
        self.assertEqual(status, 2, reply)

    def test_release_publisher_registers(self):
        self.gh.users['helper'] = {'login': 'helper', 'created_at': '2021-01-01T00:00:00Z'}
        self.gh.release(self.repo, 'v1.0.1', manifest(version='1.0.1'),
                        {'app.zip': fake.plugin_package(version='1.0.1')}, author='helper')
        self.assertEqual(self.run_it('add', 'helper')[0], 0)

    def test_others_cant(self):
        self.gh.users['mallory'] = {'login': 'mallory', 'created_at': '2021-01-01T00:00:00Z'}
        status, reply = self.run_it('add', 'mallory')
        self.assertEqual(status, 1)
        self.assertIn('Only', reply)
        self.assertEqual(self.registry(), [])

    def test_new_accounts_wait(self):
        self.gh.users['someone']['created_at'] = crawl.now()
        status, reply = self.run_it('add', 'someone')
        self.assertEqual(status, 1)
        self.assertIn('30 days', reply)

    def test_failing_release_refused(self):
        self.gh.release(self.repo, 'v2', manifest(category='shells'), {'app.zip': fake.plugin_package()})
        status, reply = self.run_it('add', 'someone')
        self.assertEqual(status, 1)
        self.assertIn('format', reply)

    def test_taken_name_refused(self):
        other = self.gh.add_repo('alice/stars')
        self.gh.release(other, 'v1', manifest(), {'app.zip': fake.plugin_package()})
        self.register(other)
        self.crawl()
        status, reply = self.run_it('add', 'someone')
        self.assertEqual(status, 1)
        self.assertIn('belongs to alice/stars', reply)

    def test_organisation_with_a_workflow_release(self):
        org = self.gh.add_repo('digiex/thing')
        self.gh.users['jesse'] = {'login': 'jesse', 'created_at': '2020-01-01T00:00:00Z'}
        self.gh.release(org, 'v1', manifest(), {'app.zip': fake.plugin_package('thing', assembly='Digiex.Thing')},
                        author='github-actions[bot]')
        status, reply = self.run_it('add', 'jesse', 'digiex/thing')
        self.assertEqual(status, 1)
        self.assertIn('maintainers', reply)
        self.gh.release(org, 'v2', manifest(version='2', maintainers=['Jesse']),
                        {'app.zip': fake.plugin_package('thing', version='2', assembly='Digiex.Thing')},
                        author='github-actions[bot]')
        status, reply = self.run_it('add', 'jesse', 'digiex/thing')
        self.assertEqual(status, 0, reply)

    def test_maintainers_are_checked(self):
        _, problems = checks.check_manifest(json.dumps(manifest(maintainers=['ok-name', 'bad name'])).encode(),
                                            {'app.zip': 1})
        self.assertIn('maintainers', problems[0])

    def test_remove(self):
        self.run_it('add', 'someone')
        self.gh.users['mallory'] = {'login': 'mallory', 'created_at': '2021-01-01T00:00:00Z'}
        self.assertEqual(self.run_it('remove', 'mallory')[0], 1)
        self.assertEqual(self.run_it('remove', 'someone')[0], 0)
        self.assertEqual(self.registry(), [])
        self.assertEqual(self.run_it('remove', 'someone')[0], 2)

    def test_unreadable_body(self):
        status, reply = register.run('add', 'someone', 'please add my app!', self.site, self.gh, root=self.root)
        self.assertEqual(status, 1)

    def test_parse_repo(self):
        for text, want in (('someone/starfall', ('someone', 'starfall')),
                           ('https://github.com/someone/star.fall.git', ('someone', 'star.fall')),
                           ('`someone/starfall`', ('someone', 'starfall')),
                           ('https://evil.com/someone/starfall', None),
                           ('someone/starfall; rm -rf /', None)):
            self.assertEqual(register.parse_repo('### Repository\n\n%s\n' % text), want, text)


if __name__ == '__main__':
    unittest.main()


class CatalogueTests(Folder):
    def setUp(self):
        super().setUp()
        self.write('sources.json', {'catalogues': [{'id': 'cat', 'name': 'A Catalogue', 'url': fake.CATALOGUE_URL,
                                                     'categories': {'ports': 'games', 'tools': 'apps'}}]})
        self.starship = self.gh.add_repo('xeno/starship-xenon')
        self.package = fake.zip_of({'starship.xex': b'XEX2' + b'\0' * 20, 'README.txt': b'hi'})
        self.app = fake.catalogue_app(self.gh, 'starship', 'xeno/starship-xenon', self.package,
                                      launch='starship.xex')
        fake.publish_catalogue(self.gh, [self.app])

    def statuses(self, via='cat'):
        return [s for s in self.site_file('status.json')['repos'] if s.get('via') == via]

    def test_lists_catalogue_apps(self):
        listed, _ = self.crawl()
        a = listed[0]
        self.assertEqual((a['id'], a['repoId'], a['category'], a['format'], a['install'], a['launch']),
                         ('xeno/starship-xenon', self.starship, 'games', 'xex', 'Apps/starship', 'starship.xex'))
        self.assertEqual((a['via']['id'], a['needs'], a['package']['sha256']),
                         ('cat', 'Your game files', self.app['package']['sha256']))
        self.assertEqual(a['screenshots'], ['https://catalogue.example/shots/starship.png'])
        self.assertIn('What\'s new: Faster.', a['description'])

    def test_package_must_be_the_catalogue_one(self):
        self.gh.files[self.app['package']['url']] = self.package + b'x'
        listed, _ = self.crawl()
        self.assertEqual(listed, [])
        self.assertIn('isn\'t the one the catalogue gives', self.statuses()[0]['problems'][0])

    def test_package_checked_like_any(self):
        bad = fake.catalogue_app(self.gh, 'bad', 'xeno/starship-xenon', fake.zip_of({'bad.xex': b'ELF!'}),
                                 launch='bad.xex')
        fake.publish_catalogue(self.gh, [bad])
        listed, _ = self.crawl()
        self.assertEqual(listed, [])
        self.assertIn('XEX2', self.statuses()[0]['problems'][0])

    def test_not_github_and_gone(self):
        fake.publish_catalogue(self.gh, [dict(self.app, source='https://gitlab.com/x/y'),
                                         dict(self.app, id='other', source='https://github.com/nobody/nothing')])
        listed, _ = self.crawl()
        self.assertEqual(listed, [])
        problems = [s['problems'][0] for s in self.statuses()]
        self.assertIn('isn\'t a GitHub repository', problems[0])
        self.assertIn('no public repository', problems[1])

    def test_owner_registration_replaces_it_and_keeps_its_folder(self):
        self.crawl()
        self.gh.release(self.starship, 'v1.1', manifest(name='Starship', category='games', fmt='xex',
                                                         version='1.1', launch='starship.xex'),
                        {'app.zip': self.package})
        status, reply = register.run('add', 'xeno', '### Repository\n\nxeno/starship-xenon', self.site, self.gh,
                                     root=self.root)
        self.assertEqual(status, 0, reply)
        with open(os.path.join(self.root, 'apps.json')) as f:
            self.registered = json.load(f)['apps']
        listed, _ = self.crawl()
        self.assertEqual(len(listed), 1)
        a = listed[0]
        self.assertEqual((a['version'], a.get('via'), a['install']), ('1.1', None, 'Apps/starship'))
        self.assertEqual(self.statuses()[0]['replacedBy'], 'its own listing')
        # Later releases come from the repository alone.
        self.gh.release(self.starship, 'v1.2', manifest(category='games', fmt='xex', version='1.2',
                                                         launch='starship.xex'), {'app.zip': self.package})
        self.assertEqual(self.crawl()[0][0]['version'], '1.2')

    def test_owner_removal_takes_the_catalogue_listing_off(self):
        self.crawl()
        self.gh.users['mallory'] = {'login': 'mallory', 'created_at': '2020-01-01T00:00:00Z'}
        body = '### Repository\n\nxeno/starship-xenon'
        self.assertEqual(register.run('remove', 'mallory', body, self.site, self.gh, root=self.root)[0], 1)
        status, reply = register.run('remove', 'xeno', body, self.site, self.gh, root=self.root)
        self.assertEqual(status, 0, reply)
        self.assertIn('cat goes too', reply)
        listed, _ = self.crawl()
        self.assertEqual(listed, [])
        self.assertIn('took it off', self.statuses()[0]['problems'][0])
        self.assertEqual(register.run('remove', 'xeno', body, self.site, self.gh, root=self.root)[0], 2)
        # Registering it again brings it back, as its own.
        self.gh.release(self.starship, 'v1.1', manifest(category='games', fmt='xex', version='1.1',
                                                         launch='starship.xex'), {'app.zip': self.package})
        self.assertEqual(register.run('add', 'xeno', body, self.site, self.gh, root=self.root)[0], 0)
        with open(os.path.join(self.root, 'apps.json')) as f:
            data = json.load(f)
        self.assertEqual(data['optedOut'], [])
        self.registered = data['apps']
        self.assertEqual(self.crawl()[0][0]['version'], '1.1')

    def test_older_serial_refused(self):
        self.crawl()
        fake.publish_catalogue(self.gh, [dict(self.app, version='9.0.0.0')], serial=5)
        self.assertEqual(self.crawl()[0][0]['version'], '9.0.0.0')
        fake.publish_catalogue(self.gh, [self.app], serial=4)
        listed, _ = self.crawl()
        self.assertEqual(listed[0]['version'], '9.0.0.0')
        self.assertIn('older', self.site_file('status.json')['catalogues'][0]['problems'][0])

    def test_unchanged_catalogue_downloads_nothing(self):
        self.crawl()
        before = (len(self.gh.downloads), self.site_bytes('index.json', 'status.json'))
        self.crawl()
        self.assertEqual((len(self.gh.downloads), self.site_bytes('index.json', 'status.json')), before)

    def test_installed_folder_kept_from_a_newcomer(self):
        self.crawl()
        newcomer = self.gh.add_repo('bob/starship')
        self.gh.release(newcomer, 'v1', manifest(category='games', fmt='xex'), {'app.zip': fake.xex_package()})
        self.register(newcomer)
        listed, _ = self.crawl()
        installs = {a['id']: a['install'] for a in listed}
        self.assertEqual(installs, {'bob/starship': 'Apps/starship-2', 'xeno/starship-xenon': 'Apps/starship'})

    def test_blocklist_applies(self):
        self.write('blocklist.json', {'users': ['xeno']})
        listed, _ = self.crawl()
        self.assertEqual(listed, [])

    def test_a_failed_download_keeps_the_last_good(self):
        self.crawl()
        fake.publish_catalogue(self.gh, [fake.catalogue_app(self.gh, 'starship', 'xeno/starship-xenon',
                                                            fake.zip_of({'starship.xex': b'XEX2v2'}),
                                                            version='2.0.0.0',
                                                            launch='starship.xex')], serial=2)
        real = self.gh.download
        self.gh.download = lambda *a: (_ for _ in ()).throw(OSError('reset'))
        listed, _ = self.crawl()
        self.assertEqual(listed[0]['version'], '1.0.0.0')
        self.gh.download = real
        listed, _ = self.crawl()
        self.assertEqual(listed[0]['version'], '2.0.0.0')


class SevenZipTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def path(self, data):
        p = os.path.join(self.dir, 'p.7z')
        with open(p, 'wb') as f:
            f.write(data)
        return p

    def test_reads_names_sizes_and_heads(self):
        from store import sevenzip
        for coder in ('lzma2', 'copy'):
            info = sevenzip.read(self.path(fake.sevenzip_of({'A/a.xex': b'XEX2' + b'\0' * 50, 'A/b/c.txt': b'hi'},
                                                            dirs=['A/d'], coder=coder)), want=['A/a.xex'])
            self.assertEqual(info['files'], [('A/a.xex', 54, False), ('A/b/c.txt', 2, False), ('A/d', 0, True)])
            self.assertEqual((info['unpacked'], info['heads']), (56, {'A/a.xex': b'XEX2'}))

    def test_damage_is_found(self):
        from store import sevenzip
        data = bytearray(fake.sevenzip_of({'a.xex': b'XEX2' * 100}, coder='copy'))
        data[40] ^= 1
        with self.assertRaisesRegex(sevenzip.Error, 'CRC'):
            sevenzip.read(self.path(bytes(data)))
        with self.assertRaisesRegex(sevenzip.Error, 'isn\'t a 7z'):
            sevenzip.read(self.path(fake.xex_package()))

    def test_size_limit(self):
        from store import sevenzip
        with self.assertRaisesRegex(sevenzip.Error, 'larger'):
            sevenzip.read(self.path(fake.sevenzip_of({'a.xex': b'XEX2' * 1000})), max_unpacked=100)

    def test_folder_sizes_count_too(self):
        from store import sevenzip
        data = fake.sevenzip_of({'a.xex': b'XEX2' * 1000}, hidden=True)
        self.assertEqual(sevenzip.read(self.path(data))['files'], [])
        with self.assertRaisesRegex(sevenzip.Error, 'larger'):
            sevenzip.read(self.path(data), max_unpacked=100)

    def check(self, files, folder='Game'):
        return checks.check_7z_package(self.path(fake.sevenzip_of(files)), folder)

    def test_launch_is_found(self):
        x = b'XEX2' + b'\0' * 8
        self.assertEqual(self.check({'default.xex': x, 'other.xex': x})[0]['launch'], 'default.xex')
        self.assertEqual(self.check({'Top/game.xex': x, 'Top/data.bin': b'1'})[0]['launch'], 'game.xex')
        self.assertEqual(self.check({'Game.xex': x, 'Game-boot.xex': x})[0]['launch'], 'Game.xex')
        info, problems = self.check({'a.xex': x, 'b.xex': x})
        self.assertIn('several executables', problems[0])
        info, problems = self.check({'One/default.xex': x, 'Two/default.xex': x})
        self.assertIn('no executable at its root', problems[0])
        self.assertIn('XEX2', self.check({'game.xex': b'ELF!'})[1][0])

    def test_name_problems_are_counted_past_three(self):
        x = b'XEX2'
        files = {'default.xex': x}
        files.update({'%02d' % i + 'x' * 45: b'1' for i in range(6)})
        problems = self.check(files)[1]
        self.assertEqual(len(problems), 4)
        self.assertIn('3 more of its names', problems[3])


class FeedParseTests(unittest.TestCase):
    def test_parse(self):
        from store import feeds
        sections, problems = feeds.parse('[a]\nitemTitle=A=1\n; [b]\n[A]\nitemTitle=again\n[c]\nItemDescription=x\\ny\n')
        self.assertEqual(sections, [('a', {'itemtitle': 'A=1'}), ('c', {'itemdescription': 'x\\ny'})])
        self.assertIn('twice', problems[0])
        self.assertEqual(feeds.text_of('x\\n\\ny'), 'x\n\ny')

    def test_key_ids_are_negative_and_stable(self):
        from store import feeds
        a = feeds.key_id('mods.example/games/snake')
        self.assertLess(a, 0)
        self.assertEqual(a, feeds.key_id('mods.example/games/snake'))
        self.assertNotEqual(a, feeds.key_id('mods.example/apps/snake'))


class FeedTests(Folder):
    X = b'XEX2' + b'\0' * 30

    def setUp(self):
        super().setUp()
        self.write('sources.json', {'feeds': [{
            'id': 'mods', 'name': 'Mods (Someone\'s store)', 'url': fake.FEED_MAIN, 'page': fake.FEED_HOST + '/store',
            'userAgent': fake.FEED_AGENT, 'types': {'App': 'apps', 'Homebrew': 'games'},
            'exclude': {'games/theirs': 'it is someone else\'s'}}]})
        self.snake = fake.sevenzip_of({'Snake/snake.xex': self.X, 'Snake/data.bin': b'1'})
        self.games = fake.feed_list(self.gh, 'games', [
            ('snake', {'itemTitle': 'Snake', 'itemVersion': '1.0', 'itemAuthor': 'Ann',
                       'itemDescription': 'A snake game.\\n\\nREQUIRES PURCHASED GAME FILES', 'path': 'Snake\\',
                       'package': self.snake}),
        ])
        self.other = fake.feed_list(self.gh, 'other', [('plugin', {'itemTitle': 'P', 'path': 'Usb0:\\P\\',
                                                                     'package': self.snake})])
        fake.feed_main(self.gh, [('games', self.games, 'Homebrew'), ('other', self.other, 'Other')])

    def statuses(self):
        return [s for s in self.site_file('status.json')['repos'] if s.get('via') == 'mods']

    def problems(self):
        return {s['catalogueId']: s['problems'] for s in self.statuses()}

    def test_lists_feed_apps(self):
        listed, _ = self.crawl()
        self.assertEqual(len(listed), 1)
        a = listed[0]
        from store import feeds
        self.assertEqual((a['id'], a['repoId'], a['category'], a['install'], a['launch'], a['version']),
                         ('mods.example/games/snake', feeds.key_id('mods.example/games/snake'), 'games',
                          'Apps/Snake', 'snake.xex', '1.0'))
        self.assertEqual(a['package']['sha256'], hashlib.sha256(self.snake).hexdigest())
        self.assertEqual((a['package']['archive'], a['package']['size'], a['package']['unpacked']),
                         ('7z', len(self.snake), len(self.X) + 1))
        self.assertEqual(a['via'], {'id': 'mods', 'name': 'Mods (Someone\'s store)', 'url': fake.FEED_HOST + '/store'})
        self.assertEqual((a['author'], a['needs'], a['source']), ('Ann', 'Your own copy of the game\'s files',
                                                                  fake.FEED_HOST + '/store'))
        self.assertIn('\n\nREQUIRES', a['description'])
        cat = self.site_file('status.json')['catalogues'][0]
        self.assertIn('other', ' '.join(cat['problems']))

    def test_user_agent_only_for_the_feed(self):
        self.crawl()
        feed = [agent for url, agent in self.gh.agents if url.startswith(fake.FEED_HOST)]
        self.assertTrue(feed)
        self.assertEqual(set(feed), {fake.FEED_AGENT})
        self.assertEqual({agent for url, agent in self.gh.agents if not url.startswith(fake.FEED_HOST)}, set())

    def test_user_agent_never_reaches_github_api(self):
        from store.github import Api
        r = Api(token='t')._request('https://api.github.com/repos/a/b', {}, 'X (Aurora)')
        self.assertEqual(r.get_header('User-agent'), 'Silverdash360-Store')
        r = Api(token='t')._request(fake.FEED_MAIN, {}, 'X (Aurora)')
        self.assertEqual(r.get_header('User-agent'), 'X (Aurora)')
        self.assertIsNone(r.get_header('Authorization'))

    def test_refusals_say_why(self):
        bad = fake.feed_list(self.gh, 'games', [
            ('parts', {'itemTitle': 'Parts', 'path': 'Parts\\', 'package': self.snake,
                       'dataurlpart2': fake.FEED_HOST + '/wiki/images/x.7z'}),
            ('usb', {'itemTitle': 'Usb', 'path': 'Copy to USB Drive\\Usb\\', 'package': self.snake}),
            ('page', {'itemTitle': 'Page', 'path': 'Page\\', 'dataurl': fake.FEED_HOST + '/wiki/File:Page.7z'}),
            ('elsewhere', {'itemTitle': 'Else', 'path': 'Else\\', 'package': self.snake,
                           'dataurl': 'https://elsewhere.example/wiki/images/e.7z'}),
            ('notxex', {'itemTitle': 'NotXex', 'path': 'NotXex\\',
                        'package': fake.sevenzip_of({'a/default.xex': self.X, 'b/default.xex': self.X})}),
            ('zip', {'itemTitle': 'Zip', 'path': 'Zip\\', 'package': fake.xex_package(),
                     'dataurl': fake.FEED_HOST + '/wiki/images/z.7z'}),
            ('theirs', {'itemTitle': 'Theirs', 'path': 'Theirs\\', 'package': self.snake}),
        ])
        self.assertEqual(bad, self.games)
        listed, _ = self.crawl()
        self.assertEqual(listed, [])
        p = self.problems()
        self.assertIn('several parts', p['games/parts'][0])
        self.assertIn('folder of its own', p['games/usb'][0])
        self.assertIn('isn\'t a file on mods.example', p['games/page'][0])
        self.assertIn('isn\'t a file on mods.example', p['games/elsewhere'][0])
        self.assertIn('no executable at its root', p['games/notxex'][0])
        self.assertIn('isn\'t a 7z archive', p['games/zip'][0])
        self.assertIn('someone else', p['games/theirs'][0])
        self.assertNotIn('https://elsewhere.example/wiki/images/e.7z', self.gh.downloads)

    def test_folders_first_come(self):
        fake.feed_list(self.gh, 'games', [
            ('snake', {'itemTitle': 'Snake', 'path': 'Snake\\', 'package': self.snake}),
            ('snake2', {'itemTitle': 'Snake 2', 'path': 'Snake\\', 'package': self.snake,
                        'dataurl': fake.FEED_HOST + '/wiki/images/s2.7z'}),
        ])
        listed, _ = self.crawl()
        self.assertEqual([a['name'] for a in listed], ['Snake'])
        self.assertIn('belongs to', self.problems()['games/snake2'][0])

    def test_github_source_is_keyed_by_its_repository(self):
        rid = self.gh.add_repo('ann/snake')
        fake.feed_list(self.gh, 'games', [
            ('snake', {'itemTitle': 'Snake', 'itemDescription': 'A game. Source: https://github.com/ann/snake',
                       'path': 'Snake\\', 'package': self.snake})])
        listed, _ = self.crawl()
        a = listed[0]
        self.assertEqual((a['id'], a['repoId'], a['source']), ('ann/snake', rid, 'https://github.com/ann/snake'))
        # The owner's own registration replaces it, in the same folder.
        self.gh.release(rid, 'v2', manifest(name='Snake', category='games', fmt='xex', version='2.0',
                                            launch='snake.xex'),
                        {'app.zip': fake.zip_of({'snake.xex': self.X})})
        status, reply = register.run('add', 'ann', '### Repository\n\nann/snake', self.site, self.gh, root=self.root)
        self.assertEqual(status, 0, reply)
        with open(os.path.join(self.root, 'apps.json')) as f:
            self.registered = json.load(f)['apps']
        listed, _ = self.crawl()
        self.assertEqual([(a['version'], a.get('via'), a['install']) for a in listed], [('2.0', None, 'Apps/Snake')])
        # And "Remove my app" takes the feed's listing off too.
        status, reply = register.run('remove', 'ann', '### Repository\n\nann/snake', self.site, self.gh,
                                     root=self.root)
        self.assertEqual(status, 0, reply)
        self.assertIn('mods goes too', reply)
        with open(os.path.join(self.root, 'apps.json')) as f:
            self.registered = json.load(f)['apps']
        listed, _ = self.crawl()
        self.assertEqual(listed, [])
        self.assertIn('took it off', self.problems()['games/snake'][0])

    def test_blocklist_names_a_feed_app(self):
        self.write('blocklist.json', {'repos': ['mods.example/games/snake']})
        listed, _ = self.crawl()
        self.assertEqual(listed, [])
        self.assertIn('owner has taken it off', self.problems()['games/snake'][0])

    def test_unchanged_runs_download_nothing(self):
        self.crawl()
        before = (len(self.gh.downloads), self.site_bytes('index.json', 'status.json'))
        self.crawl()
        self.assertEqual((len(self.gh.downloads), self.site_bytes('index.json', 'status.json')), before)

    def test_unreadable_list_keeps_the_last_good(self):
        self.crawl()
        self.gh.files[self.games] = b'<!DOCTYPE html><html><title>Just a moment...</title></html>'
        listed, _ = self.crawl()
        self.assertEqual([a['name'] for a in listed], ['Snake'])
        self.assertIn('CloudFlare', ' '.join(self.site_file('status.json')['catalogues'][0]['problems']))
        del self.gh.files[fake.FEED_MAIN]
        listed, _ = self.crawl()
        self.assertEqual([a['name'] for a in listed], ['Snake'])

    def test_a_replaced_package_is_checked_again(self):
        from store import feeds
        self.crawl()
        url = fake.FEED_HOST + '/wiki/images/1/11/snake.7z'
        self.gh.files[url] = fake.sevenzip_of({'Snake/snake.xex': self.X + b'v2'})
        self.assertEqual(self.crawl()[0][0]['package']['sha256'], hashlib.sha256(self.snake).hexdigest())
        cache = self.site_file('cache.json')
        cache['feeds']['mods']['packages'][url]['checked'] -= feeds.REVALIDATE + 1
        with open(os.path.join(self.site, 'cache.json'), 'w') as f:
            json.dump(cache, f)
        self.assertEqual(self.crawl()[0][0]['package']['sha256'], hashlib.sha256(self.gh.files[url]).hexdigest())

    def test_a_failed_download_keeps_the_last_good(self):
        self.crawl()
        fake.feed_list(self.gh, 'games', [('snake', {'itemTitle': 'Snake', 'itemVersion': '2.0', 'path': 'Snake\\',
                                                     'package': fake.sevenzip_of({'snake.xex': self.X + b'2'})})])
        real = self.gh.download_changed
        self.gh.download_changed = lambda *a, **k: (_ for _ in ()).throw(OSError('reset'))
        self.assertEqual(self.crawl()[0][0]['version'], '1.0')
        self.gh.download_changed = real
        self.assertEqual(self.crawl()[0][0]['version'], '2.0')

    def test_a_gone_package_is_not_asked_about_each_run(self):
        url = fake.FEED_HOST + '/wiki/images/1/11/snake.7z'
        del self.gh.files[url]
        self.crawl()
        self.assertIn('isn\'t there (404)', self.problems()['games/snake'][0])
        asked = len([u for u, _ in self.gh.agents if u == url])
        self.crawl()
        self.assertEqual(len([u for u, _ in self.gh.agents if u == url]), asked)

    def test_downloads_per_run_are_limited(self):
        from store import feeds
        fake.feed_list(self.gh, 'games', [
            ('snake', {'itemTitle': 'Snake', 'path': 'Snake\\', 'package': self.snake}),
            ('worm', {'itemTitle': 'Worm', 'path': 'Worm\\', 'package': fake.sevenzip_of({'worm.xex': self.X})})])
        old, feeds.DOWNLOADS_PER_RUN = feeds.DOWNLOADS_PER_RUN, 1
        try:
            self.assertEqual([a['name'] for a in self.crawl()[0]], ['Snake'])
            self.assertIn('waits its turn', self.problems()['games/worm'][0])
            self.assertEqual(sorted(a['name'] for a in self.crawl()[0]), ['Snake', 'Worm'])
        finally:
            feeds.DOWNLOADS_PER_RUN = old
