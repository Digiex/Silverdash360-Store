"""The store's web page, index.html: every item as a cover, in Silverdash360's look, with filters.

The files it needs are in web/ beside this. site.css, site.js, words.json and favicon.png are the website's design,
shared with Silverdash360's docs and copied from that repository by its tools/site_words.py: change them there.
store.css and store.js are the store's own. The page lists everything without scripts too, in English."""
import hashlib
import html
import json
import os
import shutil

WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'web')
FILES = ('site.css', 'site.js', 'store.css', 'store.js', 'favicon.png')

SITE = 'https://digiex.github.io/Silverdash360/'
REPO = 'https://github.com/Digiex/Silverdash360-Store'

# What an app runs on, in words.
PLATFORM_NAMES = {'xbox360': 'Xbox 360', 'windows': 'Windows', 'managed': 'Xbox 360 and Windows'}

# The languages as each says itself, in the order the docs have them.
LANGUAGES = (('en', 'English'), ('es', 'español'), ('pt', 'português'), ('de', 'Deutsch'), ('nl', 'Nederlands'),
             ('fr', 'français'), ('it', 'italiano'), ('ja', '日本語'), ('ko', '한국어'), ('zh_TW', '中文 (繁體)'),
             ('zh_CN', '中文 (简体)'), ('pl', 'polski'), ('ru', 'русский'), ('sv', 'svenska'), ('nb', 'norsk (bokmål)'),
             ('tr', 'Türkçe'), ('da', 'dansk'), ('fi', 'suomi'), ('el', 'Ελληνικά'), ('hu', 'magyar'),
             ('sk', 'slovenčina'), ('cs', 'čeština'), ('uk', 'українська'))

HUES = ('#7a4038', '#5d3f7a', '#3d6b3a', '#2f5f86', '#7a5a2e', '#2f6f6a', '#7a3a5c', '#4b5560')

WALL = ('<div class="wall" aria-hidden="true"><svg viewBox="0 0 100 100" fill="none" stroke="#5d7282">'
        '<circle cx="50" cy="50" r="48" stroke-width=".3"/><circle cx="50" cy="50" r="38" stroke-width="5" '
        'opacity=".28"/><circle cx="50" cy="50" r="24" stroke-width=".4"/><path d="M50 12 88 50 50 88 12 50Z" '
        'stroke-width="2.4" opacity=".35"/><path d="M50 30 70 50 50 70 30 50Z" fill="#5d7282" opacity=".25" '
        'stroke="none"/></svg></div>')


def e(text):
    return html.escape(str(text), quote=True)


def script_json(data):
    """JSON to put in a <script>: nothing in it ends the element."""
    return json.dumps(data, ensure_ascii=False).replace('<', '\\u003c')


def web_url(url):
    """An address from an entry, when it's one of the web's: never a javascript: one."""
    return url if str(url).lower().startswith(('https://', 'http://')) else '#'


def plain_name(name):
    """A name to sort by: without the marks and brackets some start with."""
    return name.lstrip(' [(').lower()


def initials(name):
    words, inside = [], 0
    cleaned = ''
    for c in name:
        inside += c in '[('
        if not inside:
            cleaned += c
        inside -= c in ')]' and inside > 0
    for c in '-_./':
        cleaned = cleaned.replace(c, ' ')
    words = cleaned.split() or name.split() or ['?']
    return ''.join(w[0] for w in words[:2]).upper()


def hue(name):
    value = 7
    for c in name:
        value = (value * 31 + ord(c)) & 0xffffffff
    return HUES[value % len(HUES)]


def source_of(app):
    return app['via']['id'] if app.get('via') else 'store'


def cover(app, order):
    shot = next(iter(app.get('screenshots') or []), None)
    image = shot or app.get('icon')
    if image:
        art = '<img src="%s" alt="" loading="lazy"%s>' % (e(web_url(image)), '' if shot else ' class="icon"')
    else:
        art = '<i aria-hidden="true">%s</i>' % e(initials(app['name']))
    platform = app['platform']
    strip = ''.join('<span>%s</span>' % PLATFORM_NAMES[p] for p in ('xbox360', 'windows')
                    if platform in (p, 'managed')) or '<span>%s</span>' % e(platform)
    find = ' '.join((app['name'], app['author'], app['summary'], app.get('description', ''))).lower()
    return ('<li><a class="cover" href="%s" title="%s" data-id="%s" data-platform="%s" data-category="%s" '
            'data-source="%s" data-size="%d" data-picture="%d" data-order="%d" data-find="%s"><span class="strip %s">%s'
            '</span><span class="art" style="--hue:%s">%s</span><span class="under"><b>%s</b><small>%s</small></span>'
            '</a></li>' % (e(web_url(app['source'])), e(app['summary']), e(app['id']), e(platform),
                           e(app['category']), e(source_of(app)), app.get('package', {}).get('size') or 0,
                           2 if app.get('icon') else 1 if shot else 0, order, e(find), e(platform), strip,
                           hue(app['name']), art, e(app['name']), e(app['author'])))


def page(listed, statuses, generated, sections=()):
    with open(os.path.join(WEB, 'words.json'), encoding='utf-8') as f:
        words = json.load(f)
    en = words['en']
    # A new version of a file has a new address, so browsers don't pair it with an old page.
    version = {}
    for name in FILES:
        with open(os.path.join(WEB, name), 'rb') as f:
            version[name] = '%s?v=%s' % (name, hashlib.sha256(f.read().replace(b'\r\n', b'\n')).hexdigest()[:8])
    named = {s['id']: s['name'] for s in sections}
    sources = {}
    for a in listed:
        sources.setdefault(source_of(a), named.get(source_of(a)) or
                           (a['via']['name'] if a.get('via') else 'Silverdash360 store'))
    order = ['store'] + sorted(k for k in sources if k != 'store')
    sources = {k: sources[k] for k in order if k in sources}
    covers = [cover(a, i) for i, a in enumerate(sorted(listed, key=lambda a: (plain_name(a['name']), a['id'])))]
    credits = ''.join('<p>%s. <a href="%s">%s</a></p>' % (e(s.get('credit') or s['name']), e(web_url(s['url'])),
                                                         e(s['name'])) for s in sections)
    problems = ''.join('<li><b>%s</b>: %s</li>' % (e(s['repo']), ' '.join(e(p) for p in s['problems']))
                       for s in statuses if s['problems'])
    if problems:
        problems = '<details><summary>Problems found</summary><ul>%s</ul></details>' % problems
    languages = ''.join('<option value="%s">%s</option>' % (code, name) for code, name in LANGUAGES)
    return '''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Store - Silverdash360</title>
<meta name="description" content="%(lead)s">
<link rel="icon" type="image/png" href="%(favicon)s">
<meta name="theme-color" content="#1b242c">
<link rel="stylesheet" href="%(site_css)s">
<link rel="stylesheet" href="%(store_css)s">
</head>
<body>
<a class="skip" href="#items" data-t="store">%(store)s</a>
%(wall)s
<header class="top"><div class="wrap">
  <a class="mark" href="%(site)s" data-site="">silverdash<span>360</span></a>
  <nav class="sections" aria-label="Silverdash360">
    <a href="%(site)s" data-site="" data-t="home">%(home)s</a>
    <a href="./" aria-current="page" data-t="store">%(store)s</a>
    <a href="%(site)sinstall/" data-site="install/" id="site-docs">docs</a>
    <a href="https://digiex.github.io/Xbox360ADK/" data-t="make_app">%(make_app)s</a>
  </nav>
  <div class="aside" data-script hidden>
    <label class="vh" for="language" data-t="language">%(language)s</label>
    <select id="language" data-language>%(languages)s</select>
    <a href="%(repo)s">GitHub</a>
    <a href="https://digiex.github.io/">Digiex</a>
  </div>
</div></header>
<main class="wrap">
<h1 style="text-transform:capitalize" data-t="store">%(store)s</h1>
<p class="lead" data-t="lead">%(lead)s</p>
<div data-script hidden>
  <div class="plats" id="platforms" role="group" data-label="platform"></div>
  <div class="cats" id="categories" role="group" data-label="category"><span id="count" role="status"></span></div>
  <div class="tools" role="search">
    <label class="vh" for="q" data-t="search">%(search)s</label><input id="q" type="search" autocomplete="off" data-search>
    <label class="vh" for="source" data-t="every_source">%(every_source)s</label><select id="source"></select>
    <label class="vh" for="sort" data-t="sort">%(sort)s</label><select id="sort"></select>
  </div>
</div>
<ul class="covers" id="items">
%(covers)s
</ul>
<p id="none" data-t="none" hidden>%(none)s</p>
<button class="button" id="more" type="button" data-t="more" hidden>%(more)s</button>
<section class="makers">
  <div class="row-title"><h2 data-t="add_app">%(add_app)s</h2></div>
  <p>Register a GitHub repository once, and every release it publishes is checked and listed within half an hour.</p>
  <a class="button first" href="%(repo)s#listing-your-app">How it works</a><a class="button" href="%(repo)s/issues/new/choose">Add, remove or report an app</a><a class="button" href="status.json">Last checks</a><a class="button" href="index.json">index.json</a>
  <div style="margin-top:18px">%(credits)s%(problems)s</div>
</section>
</main>
<dialog aria-labelledby="detail-name"><button id="close" type="button" data-label="close" aria-label="%(close)s">&times;</button><div id="detail"></div></dialog>
<footer><div class="wrap"><p>The store links to its items and doesn't host them. Not affiliated with or endorsed by Microsoft. Xbox and Xbox 360 are trademarks of Microsoft.</p><span>%(generated)s</span><a href="https://digiex.net">digiex.net</a></div></footer>
<div class="legend" data-script hidden><div class="wrap">
  <span data-pad hidden><button type="button" tabindex="-1"><i class="a">A</i><span data-t="legend_a">%(legend_a)s</span></button></span>
  <button type="button" data-do="search"><i class="x">X</i><span data-t="search">%(search)s</span></button>
  <button type="button" data-do="language"><i class="y">Y</i><span data-t="language">%(language)s</span></button>
  <button type="button" data-do="sections"><i class="k">LB</i><i class="k">RB</i><span data-t="legend_sections">%(legend_sections)s</span></button>
</div></div>
<script type="application/json" id="words">%(words)s</script>
<script type="application/json" id="sources">%(sources)s</script>
<script src="%(site_js)s"></script>
<script src="%(store_js)s"></script>
</body>
</html>
''' % dict({k: e(v) for k, v in en.items()}, wall=WALL, site=SITE, repo=REPO, languages=languages,
           covers='\n'.join(covers), credits=credits, problems=problems, generated=e(generated[:10]),
           words=script_json(words), sources=script_json(sources), favicon=version['favicon.png'],
           site_css=version['site.css'], store_css=version['store.css'], site_js=version['site.js'],
           store_js=version['store.js'])


def write(site, listed, statuses, generated, sections=()):
    """index.html and the files beside it, into the site's folder."""
    with open(os.path.join(site, 'index.html'), 'w', encoding='utf-8', newline='\n') as f:
        f.write(page(listed, statuses, generated, sections))
    for name in FILES:
        shutil.copyfile(os.path.join(WEB, name), os.path.join(site, name))
