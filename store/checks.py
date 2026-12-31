"""Checks a release's manifest, package and pictures against FORMAT.md. Every check returns problems as sentences a
developer can act on; an empty list means it passed."""
import json
import os
import re
import struct
import zipfile
import zlib

MANIFEST = 'silverdash-app.json'
# The same file under a name that says nothing of this store, for a project that would rather its release didn't
# (and may read the file itself: fields the store doesn't know are ignored). The first of these a release has is its
# manifest.
MANIFESTS = (MANIFEST, 'app-manifest.json')


def manifest_name(asset_names):
    """The release's manifest asset among its asset names, None when it has none."""
    return next((n for n in MANIFESTS if n in asset_names), None)
CATEGORIES = {'apps': ('xex', 'exe', 'plugin'), 'games': ('xex', 'exe', 'plugin'), 'plugins': ('plugin',),
              'shells': ('shell',), 'dashlaunch': ('dashlaunch',)}
# The formats that are a program in a folder of its own under Apps or Games, each with its executable's ending and
# the file's first bytes: the console's xex, and a Windows PC's exe.
PROGRAMS = {'xex': ('.xex', b'XEX2', 'an Xbox 360 executable (XEX2)'), 'exe': ('.exe', b'MZ', 'a Windows executable'),
            'dashlaunch': ('.xex', b'XEX2', 'an Xbox 360 executable (XEX2)')}
# Where each goes on a drive: an app or a game in a folder of its own under Apps or Games, a DashLaunch plugin in one
# under DashLaunch, which no dashboard lists as something to start.
PROGRAM_PLACES = {'xex': 'Apps', 'exe': 'Apps', 'dashlaunch': 'DashLaunch'}
# What DashLaunch reads of a path in its launch.ini (its dll/iniparse.c): any other character ends the path there.
DASHLAUNCH_NAME = re.compile(r'^[A-Za-z0-9._\-()$ ]+$')
# The first Silverdash360 that installs a package that is the executable itself, and any exe: the store gives an
# entry of either at least this "minSilverdash", so the versions before it, which would unzip the file, don't list it.
BARE_MIN_SILVERDASH = '1.1'
# What each format runs on, the first the one it is when the manifest doesn't say. "managed" runs on both: a plugin or a
# shell is .NET code that Silverdash360 loads on the console and on a PC, unless it calls one's own APIs.
PLATFORMS = {'xex': ('xbox360',), 'exe': ('windows',), 'dashlaunch': ('xbox360',), 'files': ('xbox360',), 'plugin': ('managed', 'xbox360', 'windows'),
             'shell': ('managed', 'xbox360', 'windows')}


def default_platform(fmt):
    """The platform an entry of a format is when nothing says: xbox360 for anything not .NET."""
    return PLATFORMS.get(fmt, ('xbox360',))[0]
MAX_UNPACKED = 1 << 30
MAX_ICON = 1 << 20
MAX_SCREENSHOT = 2 << 20
MAX_SCREENSHOTS = 6
MAX_MANIFEST = 64 << 10
ID = re.compile(r'^[a-z0-9][a-z0-9._-]{0,39}$')
LOGIN = re.compile(r'^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$')
MAX_MAINTAINERS = 10
ASSEMBLY = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$')
# What the console's drives (FATX) take in a name: up to 42 characters, none of these.
FATX_BAD = set('\\/:*?"<>|') | {chr(c) for c in range(32)} | {chr(127)}
FATX_MAX = 42


def fatx_name_problem(name):
    if not name or name in ('.', '..'):
        return 'is empty or "." or ".."'
    if len(name) > FATX_MAX:
        return 'is longer than %d characters' % FATX_MAX
    bad = sorted(set(name) & FATX_BAD)
    if bad:
        return 'has a character the console can\'t store (%s)' % ' '.join(repr(c) for c in bad)
    if name != name.strip() or name.endswith('.'):
        return 'starts or ends with a space, or ends with "."'
    return None


def text(m, key, limit, required, problems, one_line=False):
    v = m.get(key)
    if v is None:
        if required:
            problems.append('The manifest has no "%s".' % key)
        return None
    if not isinstance(v, str) or not v.strip():
        problems.append('The manifest\'s "%s" isn\'t text.' % key)
        return None
    if len(v) > limit:
        problems.append('The manifest\'s "%s" is longer than %d characters.' % (key, limit))
    if one_line and ('\n' in v or '\r' in v):
        problems.append('The manifest\'s "%s" must be one line.' % key)
    return v.strip()


def check_manifest(data, assets, name=None):
    """The manifest's bytes and the release's asset names -> (the manifest's fields we use, problems). name is the
    asset it was read from, for the messages."""
    problems = []
    name = name or manifest_name(assets) or MANIFEST
    if len(data) > MAX_MANIFEST:
        return None, ['%s is larger than %d KB.' % (name, MAX_MANIFEST >> 10)]
    try:
        m = json.loads(data.decode('utf-8-sig'))
    except (UnicodeDecodeError, ValueError) as e:
        return None, ['%s isn\'t valid JSON: %s.' % (name, e)]
    if not isinstance(m, dict):
        return None, ['%s must be a JSON object.' % name]
    if m.get('schema') != 1:
        problems.append('The manifest\'s "schema" must be 1.')
    out = {
        'name': text(m, 'name', 40, True, problems, True),
        'version': text(m, 'version', 32, True, problems, True),
        'summary': text(m, 'summary', 80, True, problems, True),
        'description': text(m, 'description', 4000, False, problems),
        'minSilverdash': text(m, 'minSilverdash', 16, False, problems, True),
        'maxSilverdash': text(m, 'maxSilverdash', 16, False, problems, True),
        'license': text(m, 'license', 64, False, problems, True),
        'homepage': text(m, 'homepage', 300, False, problems, True),
        'needs': text(m, 'needs', 80, False, problems, True),
        'launch': text(m, 'launch', FATX_MAX, False, problems, True),
        'dashlaunchPlugin': text(m, 'dashlaunchPlugin', FATX_MAX, False, problems, True),
    }
    for key in ('minSilverdash', 'maxSilverdash'):
        if out[key] and not re.match(r'^\d+(\.\d+){0,3}$', out[key]):
            problems.append('The manifest\'s "%s" must be a version such as 1.0.' % key)
            out[key] = None
    if out['homepage'] and not re.match(r'^https://[^\s/]+\S*$', out['homepage']):
        problems.append('The manifest\'s "homepage" must be an https:// address.')
    category, fmt = m.get('category'), m.get('format')
    if category not in CATEGORIES:
        problems.append('The manifest\'s "category" must be one of %s.' % ', '.join(CATEGORIES))
    elif fmt not in CATEGORIES[category]:
        problems.append('A "%s" app\'s "format" must be %s.' % (category, ' or '.join(CATEGORIES[category])))
    out['category'], out['format'] = category, fmt
    platform = m.get('platform')
    if fmt in PLATFORMS:
        if platform is None:
            platform = default_platform(fmt)
        elif platform not in PLATFORMS[fmt]:
            problems.append('A "%s" app\'s "platform" must be %s.' % (fmt, ' or '.join(PLATFORMS[fmt])))
    out['platform'] = platform
    ending = PROGRAMS[fmt][0] if fmt in PROGRAMS else None
    if out['launch'] is not None:
        if not ending:
            problems.append('Only an xex or exe app, or a DashLaunch plugin, has a "launch".')
        elif program_name_problem(out['launch'], ending):
            problems.append('The manifest\'s "launch" must be the name of a %s at the package\'s root.' % ending)
    for key in ('package', 'icon'):
        v = m.get(key)
        if v is None:
            if key == 'package':
                problems.append('The manifest has no "package".')
        elif not isinstance(v, str) or v not in assets:
            problems.append('The manifest\'s "%s" (%s) isn\'t an asset of the release.' % (key, v))
        out[key] = v if isinstance(v, str) and v in assets else None
    # The package is a zip, or for a program the executable itself, installed alone in the app's folder.
    name = out['package']
    out['bare'] = bool(name and ending and name.lower().endswith(ending))
    if out['bare']:
        if program_name_problem(name, ending):
            problems.append('The package\'s name %s %s.' % (name, fatx_name_problem(name)))
        if out['launch'] and out['launch'] != name:
            problems.append('The package is the executable itself, so the manifest\'s "launch" can only be its name, '
                            '%s.' % name)
        out['launch'] = name
    elif name and not name.lower().endswith('.zip'):
        problems.append('The package must be a .zip%s.' % (' or a %s' % ending if ending else ''))
    elif fmt == 'xex' and not out['launch']:
        out['launch'] = 'default.xex'
    elif fmt == 'exe' and not out['launch']:
        problems.append('An exe app in a zip needs a "launch": the name of the .exe to start, at the package\'s root.')
    elif fmt == 'dashlaunch' and not out['launch']:
        problems.append('A DashLaunch plugin in a zip needs a "launch": the name of the plugin\'s .xex, at the '
                        'package\'s root.')
    # An app that comes with a DashLaunch plugin of its own, beside its executable in the package.
    plugin = out['dashlaunchPlugin']
    if plugin is not None:
        if fmt != 'xex' or out.get('bare'):
            problems.append('Only an xex app in a zip has a "dashlaunchPlugin": the name of a DashLaunch plugin\'s .xex '
                            'at the package\'s root, beside the app\'s.')
        elif program_name_problem(plugin, '.xex') or not DASHLAUNCH_NAME.match(plugin):
            problems.append('The manifest\'s "dashlaunchPlugin" must be the name of a .xex at the package\'s root, of '
                            'letters, digits, spaces and . _ - ( ) $ only: DashLaunch reads no other in a path.')
        elif plugin.lower() == (out['launch'] or '').lower():
            problems.append('The manifest\'s "dashlaunchPlugin" is the plugin DashLaunch loads, not the app\'s own '
                            '"launch" (%s).' % out['launch'])
    if fmt == 'dashlaunch' and out['launch'] and not DASHLAUNCH_NAME.match(out['launch']):
        problems.append('DashLaunch reads only letters, digits, spaces and . _ - ( ) $ in a path, so the plugin\'s '
                        'file can\'t be named %s.' % out['launch'])
    if ending:
        out['minSilverdash'] = needed_silverdash(out['minSilverdash'], fmt, out['bare'] or plugin is not None)
        if out['maxSilverdash'] and out['minSilverdash'] and padded_version(out['maxSilverdash']) < padded_version(out['minSilverdash']):
            problems.append('The manifest\'s "maxSilverdash" (%s) is below the lowest version that lists the app (%s).'
                            % (out['maxSilverdash'], out['minSilverdash']))
    maintainers = m.get('maintainers', [])
    if not isinstance(maintainers, list) or len(maintainers) > MAX_MAINTAINERS or \
            not all(isinstance(x, str) and LOGIN.match(x) for x in maintainers):
        problems.append('The manifest\'s "maintainers" must be a list of up to %d GitHub account names.'
                        % MAX_MAINTAINERS)
        maintainers = []
    out['maintainers'] = maintainers
    shots = m.get('screenshots', [])
    if not isinstance(shots, list) or not all(isinstance(s, str) for s in shots):
        problems.append('The manifest\'s "screenshots" must be a list of asset names.')
        shots = []
    if len(shots) > MAX_SCREENSHOTS:
        problems.append('The manifest lists more than %d screenshots.' % MAX_SCREENSHOTS)
    for s in shots:
        if s not in assets:
            problems.append('The screenshot %s isn\'t an asset of the release.' % s)
    out['screenshots'] = [s for s in shots[:MAX_SCREENSHOTS] if s in assets]
    return out, problems


def program_name_problem(name, ending):
    """Whether name isn't an executable of that ending fit for the root of an app's folder."""
    return '/' in name or '\\' in name or not name.lower().endswith(ending) or fatx_name_problem(name)


def version_key(v):
    return tuple(int(x) for x in v.split('.')) if v and re.match(r'^\d+(\.\d+){0,3}$', v) else ()


def padded_version(text):
    """A version's numbers, padded so that 1.1 and 1.1.0 are the same."""
    return tuple(([int(part) for part in text.split('.')] + [0, 0, 0, 0])[:4])


def needed_silverdash(stated, fmt, bare):
    """The entry's "minSilverdash": the manifest's, raised to the first version that can install such a package."""
    if (bare or fmt in ('exe', 'dashlaunch')) and version_key(stated) < version_key(BARE_MIN_SILVERDASH):
        return BARE_MIN_SILVERDASH
    return stated


def kind_change(previous, candidate):
    """A problem when a listed repository's new release changes between a DashLaunch plugin and anything else.

    A DashLaunch plugin loads as the console starts: nobody who installed an app gets one as its update, and a
    plugin that became an app would leave its slot in launch.ini behind. The repository lists it anew instead."""
    if not previous or not candidate:
        return None
    was, now = previous.get('format') == 'dashlaunch', candidate.get('format') == 'dashlaunch'
    if was == now:
        return None
    return ('The release is %s, and the one listed before it %s. A listed item doesn\'t change between an app and a '
            'DashLaunch plugin: publish the plugin from a repository of its own.'
            % ('a DashLaunch plugin' if now else 'not a DashLaunch plugin',
               'wasn\'t' if now else 'was one'))


def check_program(path, fmt):
    """A package that is the executable itself -> (facts for the index, problems)."""
    _, magic, what = PROGRAMS[fmt]
    try:
        with open(path, 'rb') as f:
            head = f.read(len(magic))
        size = os.path.getsize(path)
    except OSError as e:
        return {}, ['The package couldn\'t be read: %s.' % e]
    return {'unpacked': size}, [] if head == magic else ['The package isn\'t %s.' % what]


def picture_problem(data, what, png_only, max_size, square=False):
    """A picture's first bytes (the whole file for its size) -> a problem, or None."""
    if len(data) > max_size:
        return '%s is larger than %d MB.' % (what, max_size >> 20)
    if data[:8] == b'\x89PNG\r\n\x1a\n' and data[12:16] == b'IHDR':
        w, h = struct.unpack('>II', data[16:24])
        if square and (w != h or not 64 <= w <= 512):
            return '%s must be square, 64 to 512 pixels on a side (it is %dx%d).' % (what, w, h)
        return None
    if not png_only and data[:3] == b'\xff\xd8\xff':
        return None
    return '%s must be a PNG%s.' % (what, '' if png_only else ' or JPEG')


def name_problems(rels, shown=3):
    """Every name in the package that doesn't suit the console's drives, as problems: the first few, and a count."""
    bad = []
    for rel in rels:
        for part in rel.split('/'):
            p = fatx_name_problem(part)
            if p:
                bad.append('The package\'s name %s %s.' % (rel, p))
                break
    if len(bad) > shown:
        bad = bad[:shown] + ['%d more of its names don\'t suit the console\'s drives either.' % (len(bad) - shown)]
    return bad


def strip_root(names):
    """The zip's file names -> (prefix to drop, problem): files sit at the root or in one folder there."""
    files = [n for n in names if not n.endswith('/')]
    tops = {n.split('/', 1)[0] for n in files}
    if len(tops) == 1 and all('/' in n for n in files):
        return next(iter(tops)) + '/', None
    return '', None


def check_package(path, fmt, manifest_version, launch='default.xex', plugin=None):
    """The downloaded zip -> (facts for the index, problems)."""
    problems, info = [], {}
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as e:
        return info, ['The package isn\'t a zip file it can open: %s.' % e]
    with z:
        entries = z.infolist()
        names = [e.filename.replace('\\', '/') for e in entries]
        for n in names:
            if n.startswith('/') or re.match(r'^[A-Za-z]:', n) or '..' in n.split('/'):
                return info, ['The package has a path outside its folder: %s.' % n]
        prefix, _ = strip_root(names)
        files, rels = {}, []
        unpacked = 0
        for e, n in zip(entries, names):
            if n.endswith('/'):
                continue
            unpacked += e.file_size
            rel = n[len(prefix):]
            rels.append(rel)
            files[rel.lower()] = (rel, e)
        info['unpacked'] = unpacked
        if fmt != 'exe':
            # A Windows program's files go on a PC's drive, which takes longer names than the console's.
            problems += name_problems(rels)
        if unpacked > MAX_UNPACKED:
            problems.append('The package is larger than 1 GB unpacked.')
        if not files:
            return info, problems + ['The package is empty.']

        def read(name, limit):
            rel, e = files[name]
            if e.file_size > limit:
                raise ValueError('%s is too large' % rel)
            return z.read(e)

        def head(name):
            with z.open(files[name][1]) as f:
                return f.read(4)

        try:
            if fmt in PROGRAMS:
                _, magic, what = PROGRAMS[fmt]
                if launch.lower() not in files:
                    problems.append('An %s package needs %s at its root.' % (fmt, launch))
                elif head(launch.lower())[:len(magic)] != magic:
                    problems.append('%s isn\'t %s.' % (launch, what))
                if plugin:
                    if plugin.lower() not in files:
                        problems.append('The manifest\'s "dashlaunchPlugin", %s, isn\'t at the package\'s root.' % plugin)
                    elif head(plugin.lower())[:4] != b'XEX2':
                        problems.append('%s isn\'t an Xbox 360 executable (XEX2).' % plugin)
            elif fmt == 'plugin':
                for need in ('plugin.json', 'plugin.dll'):
                    if need not in files:
                        problems.append('A plugin package needs %s at its root.' % need)
                if 'plugin.dll' in files and head('plugin.dll')[:2] != b'MZ':
                    problems.append('plugin.dll isn\'t a .NET assembly.')
                if 'plugin.json' in files:
                    problems += check_plugin_json(read('plugin.json', MAX_MANIFEST), manifest_version, info)
            elif fmt == 'shell':
                dlls = [f for f in files if f.endswith('.dll')]
                if len(files) != 1 or len(dlls) != 1 or '/' in dlls[0]:
                    problems.append('A shell package holds one assembly, <id>.dll, and nothing else.')
                else:
                    rel = files[dlls[0]][0]
                    shell_id = rel[:-4]
                    if not ID.match(shell_id):
                        problems.append('The shell\'s id (%s, from its file name) must be 1 to 40 lower-case letters, '
                                        'digits, ".", "_" or "-".' % shell_id)
                    elif head(dlls[0])[:2] != b'MZ':
                        problems.append('%s isn\'t a .NET assembly.' % rel)
                    else:
                        info['shellId'] = shell_id
        except (ValueError, zipfile.BadZipFile, zlib.error, EOFError, OSError, RuntimeError,
                NotImplementedError) as e:
            problems.append('The package couldn\'t be read: %s.' % (e or type(e).__name__))
    return info, problems


def check_plugin_json(data, manifest_version, info):
    try:
        p = json.loads(data.decode('utf-8-sig'))
    except (UnicodeDecodeError, ValueError) as e:
        return ['plugin.json isn\'t valid JSON: %s.' % e]
    if not isinstance(p, dict):
        return ['plugin.json must be a JSON object.']
    problems = []
    pid, assembly = p.get('id'), p.get('assembly')
    if not isinstance(pid, str) or not ID.match(pid):
        problems.append('plugin.json\'s "id" must be 1 to 40 lower-case letters, digits, ".", "_" or "-".')
    else:
        info['pluginId'] = pid
    if not isinstance(assembly, str) or not ASSEMBLY.match(assembly):
        problems.append('plugin.json needs "assembly", the plugin\'s assembly name, such as Someone.Retro.')
    else:
        info['assembly'] = assembly
    if not isinstance(p.get('api'), int) or isinstance(p.get('api'), bool):
        problems.append('plugin.json\'s "api" must be a whole number.')
    if p.get('version') != manifest_version:
        problems.append('plugin.json\'s "version" (%s) differs from the manifest\'s (%s).' % (p.get('version'),
                                                                                           manifest_version))
    return problems


def install_folder(repo_name, taken):
    """A program's folder: the repository's name made fit for the console and for DashLaunch's paths, unique among the
    listed."""
    base = ''.join(c if DASHLAUNCH_NAME.match(c) else '_' for c in repo_name).strip(' .')[:FATX_MAX] or 'app'
    name, n = base, 2
    while name.lower() in taken:
        suffix = '-%d' % n
        name = base[:FATX_MAX - len(suffix)] + suffix
        n += 1
    return name
