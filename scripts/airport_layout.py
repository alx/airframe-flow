"""Publish site-specific report headers and staged inventory alongside the calendar."""
from datetime import date
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import re

HERE = Path(__file__).parent


def inventory(folder, data):
    stamp = data["as_of"]
    latest = next((r for r in data["daily"] if r["date"] == stamp), None)
    if not latest or latest.get('coverage') != 'full' or latest.get('disrupted'):
        return '<p class="coverage-warning">Limited coverage. Inventory estimates unavailable.</p>'
    metrics = [('active', 'Open cases'), ('aged', 'Over 30 days'),
               ('tests', 'Test circuits'), ('exits', 'Outbound')]
    stats = ''.join(f'<div><dt>{label}</dt><dd>{latest[k] if latest.get(k) is not None else "—"}</dd></div>'
                    for k, label in metrics)
    rows = []
    for a in sorted(data.get('aircraft', []), key=lambda x: x.get('last') or '', reverse=True):
        if a.get('exit') or not a.get('last') or a['last'] > stamp:
            continue
        address = a['icao'].lower()
        name = escape(a.get("registration") or address.upper())
        if re.fullmatch('[a-f0-9]{6}', address) and (folder / 'aircraft' / address / 'index.html').is_file():
            name = f'<a href="../aircraft/{address}/">{name}</a>'
        rows.append(f'<tr><th scope="row">{name}</th><td>{escape(a.get("family") or "—")}</td>'
                    f'<td>{a["last"]}</td><td>{a["age"]}</td></tr>')
    directory = ''
    if rows:
        directory = f'''<details><summary>Open aircraft by last observation</summary>
          <div class="inventory-table"><table><thead><tr><th>Aircraft</th><th>Family</th>
          <th>Last observed</th><th>Days open</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div></details>'''
    flags = []
    if data.get('status') == 'backfill':
        flags.append('Provisional history')
    if data.get('tier') == 'public':
        flags.append('Delayed data')
    flags.append('Experimental')
    return f'''<section class="inventory"><div><h2>Pipeline snapshot</h2>
      <span>{date.fromisoformat(stamp):%d %b %Y} UTC · {" · ".join(flags)}</span></div>
      <dl>{stats}</dl><p>Open cases count aircraft. Circuits and departures cover this day only.
      An outbound flight does not confirm delivery.</p>{directory}</section>'''


def airport_page(folder, route, html, data):
    site = escape(folder.name.replace('-', ' ').title())
    code = escape(data['airport'])
    if route == '':
        # Keep coverage visible and put the complete audit after the figures.
        aside = re.search(r'<aside aria-label="Data coverage".*?</aside>', html, re.S)
        if aside and 'aria-label="Explore the tracker"' in html:
            box = re.sub(r'^<aside[^>]*>', '<aside class="coverage-audit" aria-label="Data coverage">', aside[0])
            html = html.replace(aside[0], '', 1).replace('<nav aria-label="Explore the tracker"',
                                                       box + '<nav aria-label="Explore the tracker"', 1)
        if (folder / 'pipeline/index.html').is_file():
            links = f'<a href="/{folder.name}/pipeline/">Industrial pipeline →</a>'
            if (folder / 'briefing/index.html').is_file():
                links += f'<a href="/{folder.name}/briefing/">Full briefing →</a>'
            html = re.sub(r'(<header class="?hero"?>.*?)</header>',
                          lambda m: m[1] + f'<div class="site-actions">{links}</div></header>',
                          html, count=1, flags=re.S)
    elif route == 'pipeline':
        html = html.replace('Observed LFBO testing cohorts, outbound candidates, inventory ageing and Beluga logistics.',
                            f'Flight testing, outbound candidates and inventory ageing at {site} ({code}).')
        html = html.replace('LFBO · Flight-test cohorts', f'{code} · Flight-test cohorts')
        html = html.replace('local LFBO round trip', 'local round trip').replace('earlier observed LFBO movement', 'earlier observed local movement')
        html = html.replace('<h1>Industrial pipeline</h1>', f'<h1>{site} industrial pipeline</h1>')
        if re.search(r'data-summary="?true', html):
            html = re.sub(r'<p>This release contains daily summaries\..*?</p>', '', html, count=1)
            html = re.sub(r'<h2 class="?section-h"?>Daily aircraft observations</h2>',
                          lambda _: inventory(folder, data) + '<h2 class="section-h">Daily aircraft observations</h2>',
                          html, count=1)
    return html


def install(root):
    css = (HERE / 'airports.css').read_bytes()
    name = 'airports-' + sha256(css).hexdigest()[:12] + '.css'
    (root / name).write_bytes(css)
    table = (HERE / 'aircraft-list.js').read_bytes()
    script_name = 'aircraft-list-' + sha256(table).hexdigest()[:12] + '.js'
    (root / script_name).write_bytes(table)
    for path in root.glob('*/data/industrial.json'):
        folder = path.parents[1]
        data = json.loads(path.read_text())
        if not data.get('airport') or not data.get('as_of'):
            continue
        for page in [folder / 'index.html', *folder.glob('*/index.html')]:
            if not page.is_file():
                continue
            html = page.read_text()
            if 'class="af-local"' not in html or name in html:
                continue
            route = '' if page.parent == folder else page.parent.name
            html = airport_page(folder, route, html, data)
            if route == 'aircraft':
                html = html.replace('</body>', f'<script defer src="/{script_name}"></script></body>', 1)
            if route == 'pipeline':
                script = folder / 'js/pipeline.js'
                if script.is_file():
                    js = script.read_bytes().replace(b'Other LFBO flights', b'Other local flights').replace(
                        b'observed LFBO test circuits', b'observed local test circuits').replace(
                        b'Airbus candidates', b'Industrial candidates')
                    version = sha256(js).hexdigest()[:12]
                    (script.parent / f'pipeline-{version}.js').write_bytes(js)
                    html = html.replace('/js/pipeline.js', f'/js/pipeline-{version}.js')
            html = html.replace('</head>', f'<link rel="stylesheet" href="/{name}"></head>', 1)
            page.write_text(html)
