import hashlib
import json
import os
import shutil
import tempfile
import unittest

from store import web, checks, crawl, register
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

    def test_platform_by_format(self):
        for fmt, cat, platform, want in (('xex', 'apps', None, 'xbox360'), ('plugin', 'games', None, 'managed'),
                                         ('shell', 'shells', None, 'managed'), ('plugin', 'plugins', 'windows', 'windows'),
                                         ('plugin', 'apps', 'xbox360', 'xbox360'), ('xex', 'games', 'xbox360', 'xbox360')):
            more = {'platform': platform} if platform else {}
            m, problems = checks.check_manifest(json.dumps(manifest(category=cat, fmt=fmt, **more)).encode(),
                                                {'app.zip': 1})
            self.assertEqual((problems, m['platform']), ([], want), (fmt, platform))

    def test_platform_the_format_cant_run_on(self):
        for fmt, cat, platform in (('xex', 'apps', 'windows'), ('xex', 'apps', 'managed'), ('plugin', 'games', 'linux'),
                                   ('shell', 'shells', 'Windows')):
            _, problems = checks.check_manifest(
                json.dumps(manifest(category=cat, fmt=fmt, platform=platform)).encode(), {'app.zip': 1})
            self.assertEqual(len(problems), 1, (fmt, platform, problems))
            self.assertIn('"platform"', problems[0])

    def test_highest_silverdash_version(self):
        def check(**more):
            return checks.check_manifest(json.dumps(manifest(category='apps', fmt='xex', package='app.zip', **more)).encode(),
                                         {'app.zip': 1})
        m, problems = check(maxSilverdash='1.1.0')
        self.assertEqual((problems, m['maxSilverdash'], m['minSilverdash']), ([], '1.1.0', None))
        # 1.1 and 1.1.0 are one version, so an app for that version alone can say either.
        self.assertEqual(check(minSilverdash='1.1', maxSilverdash='1.1.0')[1], [])
        self.assertEqual(check(minSilverdash='1.1.0', maxSilverdash='1.1')[1], [])
        self.assertIn('"maxSilverdash"', check(maxSilverdash='newest')[1][0])
        self.assertIn('is below', check(minSilverdash='1.2', maxSilverdash='1.1.9')[1][0])
        # The lowest version the store asks of an executable that is the package counts too.
        m, problems = checks.check_manifest(json.dumps(manifest(category='apps', fmt='xex', package='MyApp.xex',
                                                                maxSilverdash='1.0')).encode(), {'MyApp.xex': 1})
        self.assertIn('is below', problems[0])

    def test_minimum_silverdash(self):
        def entries():
            return [{'id': 'a/App', 'platform': 'xbox360'},
                    {'id': 'a/Newer', 'platform': 'xbox360', 'minSilverdash': '2.0'},
                    {'id': 'a/Updater', 'platform': 'xbox360', 'category': 'plugins', 'minSilverdash': '1.1',
                     'maxSilverdash': '1.1.0'},
                    {'id': 'a/Pc', 'platform': 'windows'}]
        listed = entries()
        crawl.serve_from(listed, '1.1.1')
        by = {x['id']: x for x in listed if 'copyOf' not in x}
        # Versions below 1.1.1 list the entry made for them and nothing else of the console's.
        self.assertEqual([by[i].get('minSilverdash') for i in ('a/App', 'a/Newer', 'a/Updater', 'a/Pc')],
                         ['1.1.1', '2.0', '1.1', None])
        self.assertEqual(by['a/App']['minSilverdashOwn'], '')
        # The entry for the old versions is in every category, once in each.
        copies = [x for x in listed if 'copyOf' in x]
        self.assertEqual(sorted(x['category'] for x in copies), sorted(c for c in checks.CATEGORIES if c != 'plugins'))
        self.assertTrue(all(x['id'] == 'a/Updater' and x['copyOf'] == 'plugins' and x['maxSilverdash'] == '1.1.0'
                            for x in copies))
        # A later, higher minimum starts from what each entry said itself, and none puts that back.
        crawl.serve_from(listed, '1.5')
        self.assertEqual(by['a/App']['minSilverdash'], '1.5')
        self.assertEqual(len([x for x in listed if 'copyOf' in x]), len(checks.CATEGORIES) - 1)
        crawl.serve_from(listed, None)
        self.assertEqual(listed, entries())

    def test_package_that_is_the_executable(self):
        def check(fmt, package, **more):
            return checks.check_manifest(json.dumps(manifest(category='apps', fmt=fmt, package=package, **more)).encode(),
                                         {package: 1})
        m, problems = check('xex', 'MyApp.xex')
        self.assertEqual((problems, m['bare'], m['launch'], m['minSilverdash']),
                         ([], True, 'MyApp.xex', checks.BARE_MIN_SILVERDASH))
        m, problems = check('exe', 'Game.exe', minSilverdash='2.0')
        self.assertEqual((problems, m['bare'], m['launch'], m['platform'], m['minSilverdash']),
                         ([], True, 'Game.exe', 'windows', '2.0'))
        # A zip stays as it was, with no version asked of Silverdash.
        m, problems = check('xex', 'app.zip')
        self.assertEqual((problems, m['bare'], m['launch'], m['minSilverdash']), ([], False, 'default.xex', None))
        # An exe is new whatever it comes in, and in a zip it says which file starts it.
        m, problems = check('exe', 'app.zip', launch='Game.exe')
        self.assertEqual((problems, m['bare'], m['minSilverdash']), ([], False, checks.BARE_MIN_SILVERDASH))
        self.assertIn('"launch"', check('exe', 'app.zip')[1][0])
        for fmt, package, more, said in (('xex', 'Game.exe', {}, '.zip or a .xex'), ('exe', 'MyApp.xex', {}, '.zip or a .exe'),
                                         ('plugin', 'plugin.dll', {}, 'must be a .zip.'),
                                         ('xex', 'MyApp.xex', {'launch': 'default.xex'}, 'can only be its name'),
                                         ('xex', 'x' * 40 + '.xex', {}, '42'),
                                         ('exe', 'Game.exe', {'platform': 'xbox360'}, '"platform"')):
            problems = check(fmt, package, **more)[1]
            self.assertEqual(len(problems), 1, (package, problems))
            self.assertIn(said, problems[0])

    def test_dashlaunch_plugin(self):
        def check(package, **more):
            m = manifest(category='dashlaunch', fmt='dashlaunch', package=package, **more)
            return checks.check_manifest(json.dumps(m).encode(), {package: 1})
        m, problems = check('XenonFPS.xex')
        self.assertEqual((problems, m['bare'], m['launch'], m['platform'], m['minSilverdash']),
                         ([], True, 'XenonFPS.xex', 'xbox360', checks.BARE_MIN_SILVERDASH))
        m, problems = check('plugin.zip', launch='Thing.xex')
        self.assertEqual((problems, m['bare'], m['launch'], m['minSilverdash']),
                         ([], False, 'Thing.xex', checks.BARE_MIN_SILVERDASH))
        self.assertIn('"launch"', check('plugin.zip')[1][0])
        # DashLaunch stops reading a path at a character it doesn't take.
        self.assertIn('DashLaunch reads only', check('Thing+Plus.xex')[1][0])
        self.assertIn('DashLaunch reads only', check('plugin.zip', launch='a,b.xex')[1][0])
        self.assertIn('"platform"', check('XenonFPS.xex', platform='managed')[1][0])
        # Its own category, and only there.
        for cat, fmt in (('plugins', 'dashlaunch'), ('apps', 'dashlaunch'), ('dashlaunch', 'plugin'), ('dashlaunch', 'xex')):
            _, problems = checks.check_manifest(json.dumps(manifest(category=cat, fmt=fmt)).encode(), {'app.zip': 1})
            self.assertIn('"format"', problems[0], (cat, fmt))

    def test_a_dashlaunch_plugin_needs_silverdash_1_1_whatever_it_says(self):
        for stated in ('0.9', '1.0', '1.0.5'):
            m = manifest(category='dashlaunch', fmt='dashlaunch', package='Thing.xex', minSilverdash=stated)
            m, problems = checks.check_manifest(json.dumps(m).encode(), {'Thing.xex': 1})
            self.assertEqual((problems, m['minSilverdash']), ([], checks.BARE_MIN_SILVERDASH), stated)
        m = manifest(category='dashlaunch', fmt='dashlaunch', package='Thing.xex', minSilverdash='1.2')
        self.assertEqual(checks.check_manifest(json.dumps(m).encode(), {'Thing.xex': 1})[0]['minSilverdash'], '1.2')

    def test_a_listing_does_not_change_between_an_app_and_a_dashlaunch_plugin(self):
        app, plugin = {'format': 'xex'}, {'format': 'dashlaunch'}
        self.assertIn('DashLaunch plugin', checks.kind_change(app, plugin))
        self.assertIn('DashLaunch plugin', checks.kind_change(plugin, app))
        for before, after in ((app, app), (plugin, plugin), (None, plugin), (app, None), (app, {'format': 'exe'})):
            self.assertIsNone(checks.kind_change(before, after))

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

    def test_exe(self):
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(fake.zip_of({'Game/Game.exe': b'MZ' + b'\x00' * 60, 'Game/data.pak': b'x'}))
        try:
            self.assertEqual(checks.check_package(f.name, 'exe', '1.0.0', 'Game.exe')[1], [])
            self.assertIn('Other.exe', checks.check_package(f.name, 'exe', '1.0.0', 'Other.exe')[1][0])
            long = fake.zip_of({'Game.exe': b'MZ', 'x' * 60 + '.dll': b'MZ'})
            with open(f.name, 'wb') as g:
                g.write(long)
            self.assertEqual(checks.check_package(f.name, 'exe', '1.0.0', 'Game.exe')[1], [])
            self.assertIn('42', checks.check_package(f.name, 'xex', '1.0.0', 'default.xex')[1][0])
        finally:
            os.unlink(f.name)

    def test_the_executable_itself(self):
        for fmt, data, ok in (('xex', b'XEX2' + b'\x00' * 60, True), ('xex', b'MZ\x90\x00', False),
                              ('exe', b'MZ\x90\x00', True), ('exe', b'PK\x03\x04', False), ('xex', b'', False)):
            with tempfile.NamedTemporaryFile(delete=False) as f:
                f.write(data)
            try:
                info, problems = checks.check_program(f.name, fmt)
            finally:
                os.unlink(f.name)
            self.assertEqual(problems == [], ok, (fmt, data, problems))
            self.assertEqual(info['unpacked'], len(data))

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

    def test_a_release_whose_package_is_the_executable(self):
        xex = b'XEX2' + b'\x00' * 60
        a = self.publish('alice/Tube', manifest(category='apps', fmt='xex', package='tube.xex'), xex)
        b = self.publish('bob/Blocks', manifest(category='games', fmt='exe', package='Blocks.exe', minSilverdash='3.0',
                                                maxSilverdash='3.5'),
                         b'MZ' + b'\x00' * 60)
        c = self.publish('carol/Zipped', manifest(category='apps', fmt='xex'), fake.xex_package())
        d = self.publish('dan/Broken', manifest(category='apps', fmt='xex', package='broken.xex'), b'MZ not an xex')
        for r in (a, b, c, d):
            self.register(r)
        listed, statuses = self.crawl()
        by = {x['id']: x for x in listed}
        self.assertEqual(sorted(by), ['alice/Tube', 'bob/Blocks', 'carol/Zipped'])
        tube, blocks = by['alice/Tube'], by['bob/Blocks']
        self.assertEqual((tube['format'], tube['platform'], tube['launch'], tube['install'], tube['minSilverdash']),
                         ('xex', 'xbox360', 'tube.xex', 'Apps/Tube', checks.BARE_MIN_SILVERDASH))
        self.assertEqual(tube['package']['file'], 'tube.xex')
        self.assertEqual((tube['package']['size'], tube['package']['unpacked']), (len(xex), len(xex)))
        self.assertEqual(tube['package']['sha256'], hashlib.sha256(xex).hexdigest())
        self.assertEqual((blocks['format'], blocks['platform'], blocks['launch'], blocks['install'],
                          blocks['minSilverdash']), ('exe', 'windows', 'Blocks.exe', 'Apps/Blocks', '3.0'))
        self.assertEqual(blocks['maxSilverdash'], '3.5')
        # A zipped xex is what every Silverdash360 installs: nothing is asked of it, and it has no file name.
        self.assertNotIn('minSilverdash', by['carol/Zipped'])
        self.assertNotIn('maxSilverdash', by['carol/Zipped'])
        self.assertNotIn('file', by['carol/Zipped']['package'])
        self.assertIn('XEX2', statuses[3]['problems'][0])
        # Unchanged, it isn't downloaded again; and the folder is kept like a zipped app's.
        before = len(self.gh.downloads)
        again, _ = self.crawl()
        self.assertEqual((len(self.gh.downloads), again), (before, listed))

    def test_an_app_with_a_dashlaunch_plugin(self):
        xex = b'XEX2' + b'\x00' * 60
        files = {'default.xex': xex, 'Tune.xex': xex, 'config.ini': b'a=1'}
        a = self.publish('alice/Tune', manifest(category='apps', fmt='xex', dashlaunchPlugin='Tune.xex'),
                         fake.zip_of(files))
        b = self.publish('bob/Missing', manifest(category='apps', fmt='xex', dashlaunchPlugin='Gone.xex'),
                         fake.zip_of(files))
        c = self.publish('carol/NotXex', manifest(category='apps', fmt='xex', dashlaunchPlugin='Tune.xex'),
                         fake.zip_of(dict(files, **{'Tune.xex': b'MZ' + b'\x00' * 60})))
        for r in (a, b, c):
            self.register(r)
        listed, statuses = self.crawl()
        self.assertEqual([x['id'] for x in listed], ['alice/Tune'])
        tune = listed[0]
        self.assertEqual((tune['format'], tune['install'], tune['launch'], tune['dashlaunchPlugin'],
                          tune['minSilverdash']),
                         ('xex', 'Apps/Tune', 'default.xex', 'Tune.xex', checks.BARE_MIN_SILVERDASH))
        self.assertIn('Gone.xex', statuses[1]['problems'][0])
        self.assertIn('XEX2', statuses[2]['problems'][0])

        def check(package='app.zip', **more):
            return checks.check_manifest(json.dumps(manifest(package=package, **more)).encode(), {package: 1})[1]
        self.assertEqual(check(category='apps', fmt='xex', dashlaunchPlugin='Tune.xex'), [])
        self.assertIn('"dashlaunchPlugin"', check(category='apps', fmt='xex', dashlaunchPlugin='a+b.xex')[0])
        self.assertIn('"dashlaunchPlugin"', check(category='apps', fmt='xex', dashlaunchPlugin='sub/Tune.xex')[0])
        self.assertIn('"dashlaunchPlugin"', check(category='apps', fmt='xex', dashlaunchPlugin='Default.xex')[0])
        self.assertIn('Only an xex app in a zip', check('app.xex', category='apps', fmt='xex',
                                                        dashlaunchPlugin='Tune.xex')[0])
        self.assertIn('Only an xex app in a zip', check(category='plugins', fmt='plugin',
                                                        dashlaunchPlugin='Tune.xex')[0])
        # Without one, an xex zip is as before: every Silverdash with a store lists it.
        m, _ = checks.check_manifest(json.dumps(manifest(category='apps', fmt='xex')).encode(), {'app.zip': 1})
        self.assertIsNone(m['minSilverdash'])

    def test_a_dashlaunch_plugin_goes_in_its_own_place(self):
        xex = b'XEX2' + b'\x00' * 60
        a = self.publish('alice/FpsCounter', manifest(category='dashlaunch', fmt='dashlaunch', package='fps.xex'), xex)
        b = self.publish('bob/Hud', manifest(category='dashlaunch', fmt='dashlaunch', package='hud.zip',
                                              launch='Hud.xex'),
                         fake.zip_of({'Hud/Hud.xex': xex, 'Hud/hud.ini': b'x=1'}))
        # A folder's name is one app's, under Apps and DashLaunch alike.
        c = self.publish('carol/fpscounter', manifest(category='apps', fmt='xex'), fake.xex_package())
        d = self.publish('dan/NotOne', manifest(category='dashlaunch', fmt='dashlaunch', package='n.zip',
                                                launch='n.xex'), fake.zip_of({'other.xex': xex}))
        for r in (a, b, c, d):
            self.register(r)
        listed, statuses = self.crawl()
        by = {x['id']: x for x in listed}
        self.assertEqual(sorted(by), ['alice/FpsCounter', 'bob/Hud', 'carol/fpscounter'])
        fps, hud = by['alice/FpsCounter'], by['bob/Hud']
        self.assertEqual((fps['format'], fps['category'], fps['platform'], fps['install'], fps['launch'],
                          fps['package']['file'], fps['minSilverdash']),
                         ('dashlaunch', 'dashlaunch', 'xbox360', 'DashLaunch/FpsCounter', 'fps.xex', 'fps.xex',
                          checks.BARE_MIN_SILVERDASH))
        self.assertEqual((hud['install'], hud['launch'], hud['minSilverdash']),
                         ('DashLaunch/Hud', 'Hud.xex', checks.BARE_MIN_SILVERDASH))
        self.assertNotIn('file', hud['package'])
        self.assertEqual(by['carol/fpscounter']['install'], 'Apps/fpscounter-2')
        self.assertIn('n.xex', statuses[3]['problems'][0])
        again, _ = self.crawl()
        self.assertEqual(again, listed)

    def test_names_first_come(self):
        a = self.publish('alice/stars', manifest(), fake.plugin_package('stars', assembly='Alice.Stars'))
        b = self.publish('bob/stars', manifest(), fake.plugin_package('stars', assembly='Bob.Stars'))
        c = self.publish('carol/hub', manifest(category='shells', fmt='shell'), fake.shell_package('hub'))
        d = self.publish('dave/sys', manifest(), fake.plugin_package('sys', assembly='System.Fun'))
        e = self.publish('erin/zip', manifest(category='shells', fmt='shell'), fake.shell_package('sharpcompress'))
        for r in (a, b, c, d, e):
            self.register(r)
        listed, statuses = self.crawl()
        self.assertEqual([x['id'] for x in listed], ['alice/stars'])
        self.assertIn('belongs to alice/stars', statuses[1]['problems'][0])
        self.assertIn('Silverdash\'s own', statuses[2]['problems'][0])
        self.assertIn('starts with', statuses[3]['problems'][0])
        self.assertIn('starts with', statuses[4]['problems'][0])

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

    def test_platform_is_listed(self):
        a = self.publish('someone/starfall', manifest(), fake.plugin_package())
        b = self.publish('someone/winplug', manifest(name='Win', platform='windows'),
                         fake.plugin_package(pid='winplug', assembly='Someone.WinPlug'))
        self.register(a)
        self.register(b)
        listed, _ = self.crawl()
        self.assertEqual(sorted((x['id'], x['platform']) for x in listed),
                         [('someone/starfall', 'managed'), ('someone/winplug', 'windows')])
        page = self.site_bytes('index.html')['index.html'].decode()
        self.assertIn('data-platform="managed"', page)
        self.assertIn('<span>Xbox 360</span><span>Windows</span>', page)
        self.assertIn('data-platform="windows"', page)

    def test_page_escapes_what_developers_write(self):
        app = {'id': 'x/y"><b>', 'name': '<img src=x onerror=alert(1)>', 'version': '1', 'category': 'apps',
               'format': 'xex', 'platform': 'xbox360', 'summary': '"><script>alert(1)</script>', 'author': '<i>me</i>',
               'source': 'javascript:alert(1)', 'icon': 'javascript:alert(2)', 'package': {'size': 1},
               'via': {'id': 'v', 'name': '</script><script>alert(3)</script>'}}
        page = web.page([app], [{'repo': 'x/<y>', 'problems': ['<u>']}], '2026-01-01T00:00:00Z')
        for bad in ('<img src=x', '<script>alert', '<i>me', 'href="javascript:', 'src="javascript:', '<u>', '<y>'):
            self.assertNotIn(bad, page)

    def test_page_has_its_files_and_every_language(self):
        self.crawl()
        page = self.site_bytes('index.html')['index.html'].decode()
        for name in web.FILES:
            self.assertIn(name + '?v=', page)
            self.assertTrue(os.path.exists(os.path.join(self.site, name)))
        with open(os.path.join(web.WEB, 'words.json'), encoding='utf-8') as f:
            words = json.load(f)
        self.assertEqual([code for code, _ in web.LANGUAGES], list(words))
        for code, own in words.items():
            self.assertLessEqual(set(words['en']), set(own), code)

    def test_kept_entry_from_an_older_index_gets_a_platform(self):
        r = self.publish('someone/starfall', manifest(), fake.plugin_package())
        self.register(r)
        self.crawl()
        index = self.site_file('index.json')
        del index['apps'][0]['platform']
        with open(os.path.join(self.site, 'index.json'), 'w', encoding='utf-8') as f:
            json.dump(index, f)
        self.publish('someone/starfall', manifest(version='2.0'), fake.plugin_package(version='1.9'), tag='v2.0')
        listed, _ = self.crawl()
        self.assertEqual((listed[0]['version'], listed[0]['platform']), ('1.0.0', 'managed'))
        self.assertEqual(self.site_file('index.json')['apps'][0]['platform'], 'managed')

    def test_the_manifest_can_have_a_name_that_says_nothing_of_the_store(self):
        m = dict(manifest(), updater={'channel': 'stable'})   # a field of the project's own, which the store ignores
        r = self.gh.add_repo('someone/starfall')
        self.gh.release(r, 'v1.0.0', m, {m['package']: fake.plugin_package()}, manifest_name='app-manifest.json')
        self.register(r)
        listed, statuses = self.crawl()
        self.assertEqual(([a['version'] for a in listed], statuses[0]['problems']), (['1.0.0'], []))
        self.assertNotIn('updater', listed[0])

    def test_a_release_with_both_manifest_names_is_read_from_the_store_own(self):
        r = self.gh.add_repo('someone/starfall')
        m = manifest()
        self.gh.release(r, 'v1.0.0', m, {m['package']: fake.plugin_package(),
                                         'app-manifest.json': json.dumps(dict(m, name='The other one')).encode()})
        self.register(r)
        listed, _ = self.crawl()
        self.assertEqual([a['name'] for a in listed], [m['name']])

    def test_a_problem_names_the_manifest_as_the_release_has_it(self):
        r = self.gh.add_repo('someone/starfall')
        self.gh.release(r, 'v1.0.0', b'{nope', {'starfall.zip': fake.plugin_package()}, manifest_name='app-manifest.json')
        self.register(r)
        _, statuses = self.crawl()
        self.assertIn('app-manifest.json isn\'t valid JSON', statuses[0]['problems'][0])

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
        self.assertEqual(a['platform'], 'xbox360')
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


class NameProblemTests(unittest.TestCase):
    def test_counted_past_three(self):
        problems = checks.name_problems(['ok.xex'] + ['%02d' % i + 'x' * 45 for i in range(6)])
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
    def setUp(self):
        super().setUp()
        self.write('sources.json', {'feeds': [{
            'id': 'mods', 'name': 'Mods (Someone\'s store)', 'url': fake.FEED_MAIN, 'page': fake.FEED_HOST + '/store',
            'userAgent': fake.FEED_AGENT, 'types': {'App': 'apps', 'Homebrew': 'games', 'PublicProfile': 'apps',
                                                    'Other': 'apps'},
            'exclude': {'games/theirs': 'it is someone else\'s'}}]})
        self.games = fake.feed_list(self.gh, 'games', [
            ('snake', {'itemTitle': 'Snake', 'itemVersion': '1.0', 'itemAuthor': 'Ann', 'itemSize': '2MB',
                       'itemDescription': 'A snake game.\\n\\nREQUIRES PURCHASED GAME FILES', 'path': 'Snake\\',
                       'package': b'7z'}),
        ])
        self.live = fake.feed_list(self.gh, 'live', [('dash', {'itemTitle': 'Dash', 'path': 'C0DE7777\\00080000\\',
                                                              'package': b'7z'})])
        self.other = fake.feed_list(self.gh, 'other', [
            ('plugin', {'itemTitle': 'P', 'path': 'Usb0:\\Plugins\\P\\', 'package': b'7z'}),
            ('patch', {'itemTitle': 'Patch', 'path': 'Usb0:\\Plugins\\Patch\\Patch.xex',
                       'dataurl': fake.FEED_HOST + '/wiki/images/2/27/Patch.xex', 'package': b'XEX2'}),
            ('restore', {'itemTitle': 'Restore', 'path': 'Game:\\Scripts\\',
                         'dataurl': 'https://raw.example/Repos.ini', 'package': b'[x]'}),
        ])
        self.weird = fake.feed_list(self.gh, 'weird', [])
        fake.feed_main(self.gh, [('games', self.games, 'Homebrew'), ('live', self.live, 'PublicProfile'),
                                 ('other', self.other, 'Other'), ('weird', self.weird, 'Strange')])

    def statuses(self):
        return [s for s in self.site_file('status.json')['repos'] if s.get('via') == 'mods']

    def problems(self):
        return {s['catalogueId']: s['problems'] for s in self.statuses()}

    def listed(self):
        return {a['id'].split('/', 1)[1]: a for a in self.crawl()[0]}

    def test_lists_feed_items_without_downloading(self):
        from store import feeds
        apps = self.listed()
        self.assertEqual(sorted(apps), ['games/snake', 'live/dash', 'other/patch', 'other/plugin', 'other/restore'])
        self.assertEqual({x['platform'] for x in self.site_file('index.json')['apps']}, {'xbox360'})
        a = apps['games/snake']
        self.assertEqual((a['id'], a['repoId'], a['category'], a['format'], a['install'], a['version']),
                         ('mods.example/games/snake', feeds.key_id('mods.example/games/snake'), 'games', 'files',
                          'Apps/Snake', '1.0'))
        self.assertEqual(a['package'], {'url': fake.FEED_HOST + '/wiki/images/1/11/snake.7z', 'path': 'Snake\\',
                                        'archive': '7z', 'userAgent': fake.FEED_AGENT})
        self.assertEqual(a['target'], {'type': 'Homebrew', 'path': 'Snake\\'})
        self.assertEqual(a['via'], {'id': 'mods', 'name': 'Mods (Someone\'s store)', 'url': fake.FEED_HOST + '/store'})
        self.assertEqual((a['author'], a['needs'], a['sizeText'], a['source']),
                         ('Ann', 'Your own copy of the game\'s files', '2MB', fake.FEED_HOST + '/store'))
        self.assertIn('\n\nREQUIRES', a['description'])
        self.assertNotIn('launch', a)
        self.assertNotIn('sha256', a['package'])
        # Nothing but the lists is asked for.
        self.assertEqual({u for u, _ in self.gh.agents},
                         {fake.FEED_MAIN, self.games, self.live, self.other})
        self.assertEqual(self.gh.downloads, [])
        self.assertIn('Strange', ' '.join(self.site_file('status.json')['catalogues'][0]['problems']))

    def test_other_places_are_left_to_silverdash(self):
        apps = self.listed()
        self.assertEqual(apps['live/dash']['target'], {'type': 'PublicProfile', 'path': 'C0DE7777\\00080000\\'})
        self.assertNotIn('install', apps['live/dash'])
        patch = apps['other/patch']
        self.assertEqual((patch['target']['type'], 'archive' in patch['package'], 'install' in patch),
                         ('Other', False, False))
        # A file elsewhere is listed, but gets no User-Agent from the feed: it isn't the feed's host.
        self.assertNotIn('userAgent', apps['other/restore']['package'])

    def test_parts(self):
        fake.feed_list(self.gh, 'games', [('big', {
            'itemTitle': 'Big', 'path': 'Big\\', 'package': b'7z',
            'dataurlpart2': fake.FEED_HOST + '/wiki/images/b2.7z',
            'dataurlpart3': fake.FEED_HOST + '/wiki/images/b3.7z', 'part3path': 'Big\\Data\\'})])
        a = self.listed()['games/big']
        self.assertEqual([(p['url'][-6:], p['path']) for p in a['parts']], [('/b2.7z', 'Big\\'), ('/b3.7z', 'Big\\Data\\')])
        self.assertNotIn('install', a)

    def test_user_agent_only_for_the_feed(self):
        self.crawl()
        self.assertEqual({agent for url, agent in self.gh.agents}, {fake.FEED_AGENT})
        from store.github import Api
        r = Api(token='t')._request('https://api.github.com/repos/a/b', {}, 'X (Aurora)')
        self.assertEqual(r.get_header('User-agent'), 'Silverdash360-Store')
        r = Api(token='t')._request(fake.FEED_MAIN, {}, 'X (Aurora)')
        self.assertEqual(r.get_header('User-agent'), 'X (Aurora)')
        self.assertIsNone(r.get_header('Authorization'))

    def test_refusals_say_why(self):
        fake.feed_list(self.gh, 'games', [
            ('page', {'itemTitle': 'Page', 'path': 'Page\\', 'dataurl': fake.FEED_HOST + '/wiki/File:Page.7z'}),
            ('broken', {'itemTitle': 'Broken', 'dataurl': '\\n\\nSource: x', 'path': 'https://x'}),
            ('nopath', {'itemTitle': 'NoPath', 'package': b'7z'}),
            ('notitle', {'path': 'X\\', 'package': b'7z'}),
            ('theirs', {'itemTitle': 'Theirs', 'path': 'Theirs\\', 'package': b'7z'}),
        ])
        self.crawl()
        p = self.problems()
        self.assertIn('web page', p['games/page'][0])
        self.assertIn('isn\'t an https address', p['games/broken'][0])
        self.assertIn('no path', p['games/nopath'][0])
        self.assertIn('itemTitle', p['games/notitle'][0])
        self.assertIn('someone else', p['games/theirs'][0])

    def test_same_folder_both_listed(self):
        fake.feed_list(self.gh, 'games', [
            ('snake', {'itemTitle': 'Snake', 'path': 'Snake\\', 'package': b'7z'}),
            ('snake2', {'itemTitle': 'Snake 2', 'path': 'Snake\\', 'package': b'7z',
                        'dataurl': fake.FEED_HOST + '/wiki/images/s2.7z'})])
        apps = self.listed()
        self.assertEqual((apps['games/snake']['install'], apps['games/snake2']['install']), ('Apps/Snake', 'Apps/Snake'))

    def test_github_source_is_keyed_by_its_repository(self):
        rid = self.gh.add_repo('ann/snake')
        x = b'XEX2' + b'\0' * 30
        fake.feed_list(self.gh, 'games', [
            ('snake', {'itemTitle': 'Snake', 'itemDescription': 'A game. Source: https://github.com/ann/snake',
                       'path': 'Snake\\', 'package': b'7z'})])
        listed, _ = self.crawl()
        a = [a for a in listed if a['repoId'] == rid][0]
        self.assertEqual((a['id'], a['source']), ('ann/snake', 'https://github.com/ann/snake'))
        # The owner's own registration replaces it, in the same folder.
        self.gh.release(rid, 'v2', manifest(name='Snake', category='games', fmt='xex', version='2.0',
                                            launch='snake.xex'), {'app.zip': fake.zip_of({'snake.xex': x})})
        status, reply = register.run('add', 'ann', '### Repository\n\nann/snake', self.site, self.gh, root=self.root)
        self.assertEqual(status, 0, reply)
        with open(os.path.join(self.root, 'apps.json')) as f:
            self.registered = json.load(f)['apps']
        listed, _ = self.crawl()
        mine = [(a['version'], a.get('via'), a['install']) for a in listed if a['repoId'] == rid]
        self.assertEqual(mine, [('2.0', None, 'Apps/Snake')])
        # And "Remove my app" takes the feed's listing off too.
        status, reply = register.run('remove', 'ann', '### Repository\n\nann/snake', self.site, self.gh,
                                     root=self.root)
        self.assertEqual(status, 0, reply)
        self.assertIn('mods goes too', reply)
        with open(os.path.join(self.root, 'apps.json')) as f:
            self.registered = json.load(f)['apps']
        listed, _ = self.crawl()
        self.assertEqual([a for a in listed if a['repoId'] == rid], [])
        self.assertIn('took it off', self.problems()['games/snake'][0])

    def test_blocklist_names_a_feed_item(self):
        self.write('blocklist.json', {'repos': ['mods.example/games/snake']})
        self.assertNotIn('games/snake', self.listed())
        self.assertIn('owner has taken it off', self.problems()['games/snake'][0])

    def test_unchanged_runs_change_nothing(self):
        self.crawl()
        before = self.site_bytes('index.json', 'status.json')
        self.crawl()
        self.assertEqual(self.site_bytes('index.json', 'status.json'), before)

    def test_unreadable_list_keeps_the_last_good(self):
        self.crawl()
        self.gh.files[self.games] = b'<!DOCTYPE html><html><title>Just a moment...</title></html>'
        self.assertIn('games/snake', self.listed())
        self.assertIn('CloudFlare', ' '.join(self.site_file('status.json')['catalogues'][0]['problems']))
        del self.gh.files[fake.FEED_MAIN]
        self.assertIn('games/snake', self.listed())

    def test_a_changed_list_changes_the_listing(self):
        self.crawl()
        fake.feed_list(self.gh, 'games', [('snake', {'itemTitle': 'Snake', 'itemVersion': '2.0', 'path': 'Snake\\',
                                                     'package': b'7z'})])
        self.assertEqual(self.listed()['games/snake']['version'], '2.0')

    def test_a_section_lists_its_apps_apart(self):
        with open(os.path.join(self.root, 'sources.json')) as f:
            sources = json.load(f)
        sources['feeds'][0]['section'] = {'id': 'mods', 'name': 'Mods Store', 'credit': 'Someone\'s store'}
        self.write('sources.json', sources)
        own = self.gh.add_repo('ann/own')
        self.gh.release(own, 'v1', manifest(category='games', fmt='xex'), {'app.zip': fake.xex_package()})
        self.register(own)
        listed, _ = self.crawl()
        index = self.site_file('index.json')
        self.assertEqual(index['sections'], [{'id': 'mods', 'name': 'Mods Store', 'credit': 'Someone\'s store',
                                              'url': fake.FEED_HOST + '/store'}])
        self.assertTrue(all(a.get('section') == 'mods' for a in listed if a.get('via')))
        self.assertNotIn('section', [a for a in listed if a['id'] == 'ann/own'][0])
        with open(os.path.join(self.site, 'index.html'), encoding='utf-8') as f:
            page = f.read()
        # The page has every item in one list, each with its source, and says whose the section is.
        self.assertIn('Mods Store', page)
        self.assertIn('Someone&#x27;s store', page)
        self.assertIn('Snake', page)
        # Without the section, the same apps are back among the store's own.
        del sources['feeds'][0]['section']
        self.write('sources.json', sources)
        listed, _ = self.crawl()
        self.assertEqual(self.site_file('index.json')['sections'], [])
        self.assertFalse(any('section' in a for a in listed))

    def test_an_item_left_out_later_goes(self):
        self.crawl()
        self.assertIn('Snake', [a['name'] for a in self.site_file('index.json')['apps']])
        with open(os.path.join(self.root, 'sources.json')) as f:
            sources = json.load(f)
        sources['feeds'][0]['exclude']['games/snake'] = 'not wanted'
        self.write('sources.json', sources)
        self.crawl()
        self.assertNotIn('Snake', [a['name'] for a in self.site_file('index.json')['apps']])
        self.assertIn('The store leaves it out: not wanted.', self.problems()['games/snake'])
