"""Generate a public catalogue for private, browser-local watchlists."""
from datetime import date, timedelta
from hashlib import sha256
from html import escape, unescape
import json
from pathlib import Path
import re

if __package__:
    from .airframe_detail import ARTICLE, forecasts
    from .pages_rss import usable
else:
    from airframe_detail import ARTICLE, forecasts
    from pages_rss import usable

HERE = Path(__file__).parent


def catalogue(root):
    items = {}
    for path in sorted(root.glob('*/data/industrial.json')):
        folder = path.parents[1]
        slug = folder.name
        if not re.fullmatch('[a-z0-9-]+', slug) or not (folder / 'pipeline/index.html').exists():
            continue
        data = json.loads(path.read_text())
        if not data.get('airport') or not data.get('as_of'):
            continue
        end = date.fromisoformat(data['as_of'])
        days = {row['date']: row for row in data['daily'] if row['date'] <= end.isoformat()}
        name = slug.replace('-', ' ').title()
        flags = []
        if data.get('status') == 'backfill':
            flags.append('Provisional')
        if data.get('tier') == 'public':
            flags.append('Delayed')
        current = days.get(str(end))
        available = bool(usable(current))
        if not available:
            flags.append('Limited coverage')
        common = dict(day=str(end), flags=flags, available=available, url=f'/{slug}/pipeline/')
        history = {}
        for stamp, row in sorted(days.items())[-90:]:
            history[stamp] = ([row.get(k) for k in ('tests', 'entrants', 'returns', 'exits')]
                              if usable(row) else None)
        week = [history.get(str(end - timedelta(days=i))) for i in reversed(range(7))]
        tests = [r[0] if r else None for r in week]
        snapshot = {k: current.get(k) if available else None for k in ('active', 'aged')}
        if available:
            snapshot['tests'] = current.get('tests')
        items['site/' + slug] = dict(common, kind='Airports', title=name, extra=data['airport'],
                                     snapshot=snapshot, history=history, trend=tests)
        for group in data.get('family', []):
            family = group.get('name')
            if not family or family == 'Unknown':
                continue
            values = {k: group.get(k) if available else None for k in ('active', 'aged', 'entrants', 'exits')}
            items[f'family/{slug}/{family}'] = dict(common, kind='Programmes', title=f'{family} · {name}',
                                                     extra=data['airport'], snapshot=values)
    predictions = forecasts(root)
    for page in sorted(root.glob('airframes/*/*/index.html')):
        maker, msn = page.parent.parts[-2:]
        key = f'airframes/{maker}/{msn}'
        if not re.fullmatch('airframes/[a-z0-9-]+/[a-z0-9-]+', key):
            continue
        matches = ARTICLE.findall(page.read_text())
        if not matches:
            continue
        day = max(row[0] for row in matches)
        latest = [row for row in matches if row[0] == day]
        def labels(col):
            return ', '.join(sorted({unescape(row[col]) for row in latest}))
        items[key] = dict(kind='Aircraft', title=f'{maker.capitalize()} MSN {msn.upper()}',
                          day=day, flags=[], available=True, url=f'/{key}/', extra=labels(3),
                          aliases=sorted({unescape(r[i]) for r in matches for i in (1, 4, 5)}),
                          snapshot=dict(reg=labels(1), address=labels(4), calls=labels(5), site=labels(3)))
        if maker == 'airbus' and msn in predictions:
            r = predictions[msn]
            items[key]['flags'].append(f"Experimental delivery estimate · {r['through']}")
            for h in (7, 14, 30):
                p = r[f'probability_{h}d']
                if p is not None:
                    items[key]['snapshot'][f'p{h}'] = f'{p:.0%}'
    return items


def packed(value):
    return json.dumps(value, separators=(',', ':')).replace('<', r'\u003c')


def install(root):
    board = root / 'dashboard/index.html'
    if not board.is_file():
        return
    items = catalogue(root)
    tags = []
    for ext in ('css', 'js'):
        data = (HERE / f'personal.{ext}').read_bytes()
        name = f'personal-{sha256(data).hexdigest()[:12]}.{ext}'
        (root / name).write_bytes(data)
        tags.append(f'<link rel="stylesheet" href="/{name}">' if ext == 'css'
                    else f'<script defer src="/{name}"></script>')
    markup = (HERE / 'personal.html').read_text()
    markup += '<script id="catalogue" type="application/json">' + packed(items) + '</script>'
    board.write_text(board.read_text().replace('<!--personal-->', markup)
                     .replace('</head>', ''.join(tags) + '</head>', 1))
    # Every reader uses the same public asset. Followed IDs stay in the browser.
    home = root / 'index.html'
    if home.exists() and 'class="watch-links"' in home.read_text():
        data = packed(items).encode()
        filename = 'watchlist-' + sha256(data).hexdigest()[:12] + '.json'
        (root / filename).write_bytes(data)
        source = home.read_text().replace('<a href="/dashboard/">My dashboard</a>',
            f'<a id="my-watch" data-feed="/{filename}" href="/dashboard/">My dashboard</a>', 1)
        home.write_text(source.replace('</head>', tags[1] + '</head>', 1))
    print(f'Dashboard: {len(items)} watchable records')
    return items, ''.join(tags)


def shortcuts(root, built):
    if not built:
        return
    items, tags = built
    directory = root / 'airframes/index.html'
    if directory.exists():
        html = directory.read_text()
        directory.write_text(html.replace('<a href="/">← Production monitor</a>',
            '<a href="/">← Production monitor</a> &nbsp; <a href="/dashboard/">My dashboard →</a>', 1))
    for key, item in items.items():
        if item['kind'] == 'Programmes':
            continue
        pages = [root / item['url'].strip('/') / 'index.html']
        if key.startswith('site/'):
            pages.append(pages[0].parents[1] / 'index.html')
        for page in pages:
            if not page.exists():
                continue
            html = page.read_text()
            if 'id="follow-record"' in html:
                continue
            compact = {k: item[k] for k in ('day', 'snapshot', 'title', 'available')}
            button = (f'<span class="personal-tools"><button hidden id="follow-record" data-key="{escape(key)}" '
                      f'data-record="{escape(packed(compact))}">Follow</button>'
                      '<a href="/dashboard/">My dashboard →</a><small role="status"></small></span>')
            marker = '</h1>'
            if marker in html:
                # The profile and airport headers already contain a single H1.
                html = html.replace(marker, marker + button, 1)
                page.write_text(html.replace('</head>', tags + '</head>', 1))
