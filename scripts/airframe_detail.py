"""Render dated MSN records after the directory reads the staged Hugo histories."""
from collections import defaultdict
import csv
import json
from datetime import date
from hashlib import sha256
from html import escape, unescape
from pathlib import Path
import re
from urllib.parse import urlsplit

if __package__:
    from . import airbus_checks
else:
    import airbus_checks

HERE = Path(__file__).parent
ARTICLE = re.compile(
    r'<article>\s*<h2>([0-9-]{10}) · ([^<]+)</h2>\s*'
    r'<p>ICAO24 · (?:<a href="?(\.\./\.\./\.\./[a-z0-9-]+/aircraft/[a-f0-9]{6}/)"?>)?'
    r'([^<]+) · ([A-Fa-f0-9]{6})(?:</a>)?</p>\s*'
    r'<p>Callsigns · ([^<]+)</p>\s*<small>(.*?)</small>\s*</article>', re.S)
BODY = re.compile(r'<h1>([^<]+ MSN [^<]+)</h1>\s*<p><a href="?\.\./\.\./"?>All airframes</a></p>'
                  r'\s*<p>[^<]*</p>\s*((?:<article>.*?</article>\s*)+)', re.S)


def events(root):
    """Only join same-day observations on all identifiers, never on address alone."""
    index = defaultdict(set)
    for path in root.glob('*/data/downloads/events.csv'):
        site = path.parents[2].name
        with path.open(encoding='utf-8-sig', newline='') as stream:
            for row in csv.DictReader(stream):
                fields = [row.get(k) for k in ('date', 'icao', 'registration', 'callsign')]
                if not all(fields):
                    continue
                key = (site, *(v.upper() for v in fields))
                index[key].add((row.get('actype') or '', row.get('event_type')))
    return index


def source_label(source):
    link = re.fullmatch(r'<a href="?((?:https?://)[^"<> ]+)"?>Source</a>', source)
    if not link:
        return source
    url = unescape(link[1])
    domain = urlsplit(url).hostname or 'Source'
    name = "Phil’s Airline Fleet News" if domain == 'philsairlinefleetnews.co.uk' else domain
    return f'<a href="{escape(url)}">{escape(name)}</a>'


def reported_models(root):
    """Match only the cited report, including both possible registration roles."""
    models = defaultdict(set)
    for path in root.glob('*/data/reference/phils/deliveries.json'):
        site = path.parents[3].name
        feed = json.loads(path.read_text())
        for group in ('first_flights', 'deliveries'):
            for row in feed.get(group, []):
                if row.get('site') != site:
                    continue
                make = row.get('manufacturer') or (
                    'Airbus' if site in {'mobile', 'toulouse', 'mirabel', 'hamburg'} else '')
                title = f"{make.capitalize()} MSN {row.get('msn')}"
                for field in ('registration', 'test_registration'):
                    reg = row.get(field)
                    if reg:
                        key = (title, site, row.get('date'), reg.upper(), row.get('source_url'))
                        models[key].update(re.findall(r'\bA32[01]-[0-9]{3}[A-Z]*\b', row.get('text') or ''))
    return models


def evidence_panel(observed, reported, verified, warnings, extra):
    items = []
    for label, values in [('Observed · ADS-B', observed), ('Reported · Fleet news', reported),
                          ('Registry verified · FAA', verified)]:
        caption = label if values else label.split(' · ')[-1]
        detail = ' · '.join(sorted(values)) or 'No match shown'
        items.append(f'<div><dt>{caption}</dt><dd>{detail}</dd></div>')
    alerts = ''.join(f'<div class="discrepancy"><strong>Conflict</strong> {w}</div>'
                     for w in sorted(warnings))
    return f"""<section class="proof" aria-label="Identity evidence">
      <h2>Identity evidence</h2><dl>{''.join(items)}</dl>{alerts}{extra}
      <details><summary>Handover and financing unconfirmed</summary>
      <p>These records do not establish contractual acceptance, title transfer or financing.
      Registry dates below identify the snapshot used. Only matched records are shown.</p></details>
    </section>"""


def render(html, index, plan, style, models=None, context=None, registry=None, reports=()):
    body = BODY.search(html)
    if not body or 'id="msn-profile"' in html:
        return html
    matches = ARTICLE.findall(body[2])
    if not matches or len(matches) != html.count('<article>'):
        return html
    grouped = defaultdict(set)
    types = set()
    for day, reg, link, site, addr, calls, source in matches:
        grouped[day, reg, link, site, addr, calls].add(source)
    observed, reported, verified, warnings = set(), set(), set(), set()
    rows = []
    for key in sorted(grouped, reverse=True):
        day, reg, link, site, addr, calls = key
        signals = set()
        if link:
            for call in calls.split(', '):
                signals.update(index.get((link.split('/')[3], day, addr.upper(),
                                          unescape(reg).upper(), unescape(call).upper()), ()))
        types.update(code for code, _ in signals if code)
        if signals:
            observed.add(reg)
        for source in grouped[key]:
            if re.fullmatch(r'FAA (?:registry|deregistration) [0-9]{4}-[0-9]{2}-[0-9]{2}', source) and re.fullmatch(r'N[1-9][A-Z0-9]{0,4}', reg):
                if source.startswith('FAA deregistration'):
                    verified.add(f'{reg} (historical)')
                    continue
                verified.add(f'<a href="https://registry.faa.gov/AircraftInquiry/Search/NNumberResult?nNumberTxt={reg}">{reg}</a>')
            citation = re.fullmatch(r'<a href="?(https://philsairlinefleetnews\.co\.uk/[^"<> ]+)"?>Source</a>', source)
            if not citation:
                continue
            reported.add(reg)
            if not link or not models:
                continue
            lookup = (body[1], link.split('/')[3], day, unescape(reg).upper(), unescape(citation[1]))
            for model in models.get(lookup, ()):
                for code, _ in signals:
                    # Compare airframe family only, never infer a variant from ADS-B.
                    family = {'A20N': 'A320', 'A21N': 'A321', 'A320': 'A320', 'A321': 'A321'}.get(code)
                    if family and family != model[:4]:
                        warnings.add(f'{reg} · {day} · ADS-B metadata {code} vs fleet report {model}')
        candidate = any(kind == 'test_flight_candidate' for _, kind in signals)
        flag = '<span class="candidate">Possible test flight</span>' if candidate else ''
        action = f'<a class="activity" href="{link}">Address activity →</a>' if link else ''
        sources = ' · '.join(source_label(s) for s in sorted(grouped[key]))
        stamp = date.fromisoformat(day).strftime('%d %b %Y')
        if signals:
            sources += (f' · <a href="../../../{link.split("/")[3]}/data/downloads/events.csv">'
                        'ADS-B events (CSV)</a>')
        rows.append(f'''<li><time datetime="{day}">{stamp}</time>
          <div class="observation">
            <div class="line"><strong>{site}</strong>{flag}{action}</div>
            <dl><div><dt>Registration</dt><dd>{reg}</dd></div>
            <div><dt>Callsigns</dt><dd>{calls}</dd></div>
            <div><dt>ICAO24</dt><dd>{addr}</dd></div></dl>
            <div class="evidence">Sources &nbsp; {sources}</div>
          </div></li>''')
    days = sorted({key[0] for key in grouped})
    regs = list(dict.fromkeys(k[1] for k in sorted(grouped, reverse=True)
                             if k[1] != 'Registration unknown'))
    latest = date.fromisoformat(days[-1]).strftime('%d %b %Y')
    subtitle = ' · '.join(regs) or 'Registration unknown'
    if len(types) == 1 and not warnings:
        subtitle += ' &nbsp; / &nbsp; ' + escape(next(iter(types)))
    title = body[1]
    extra = airbus_checks.crosscheck(title, matches, context, registry or {}, reports) if context else ''
    result = f'''<div id="msn-profile">
      <header><div><a href="../../">← All airframes</a>
        <h1>{title}</h1><p>{subtitle}</p></div>{plan}</header>
      <dl class="facts"><div><dt>Last observed</dt><dd>{latest}</dd></div>
        <div><dt>Days observed</dt><dd>{len(days)}</dd></div>
        <div><dt>Registrations</dt><dd>{len(regs) or '—'}</dd></div>
        <div><dt>Sites</dt><dd>{len(set(k[3] for k in grouped))}</dd></div></dl>
      {evidence_panel(observed, reported, verified, warnings, extra)}
      <div class="line"><h2>Identity history</h2><span>Newest first · UTC</span></div>
      <ol>{''.join(rows)}</ol>
      <p class="note">Only dated matches are shown. An ICAO24 address may also appear on other aircraft.</p>
    </div>'''
    return (html[:body.start()] + result + html[body.end():]).replace('</head>', style + '</head>', 1)


def forecasts(root):
    path = root / 'delivery-probability/model.json'
    if not path.exists():
        return {}
    doc = json.loads(path.read_text())
    return {r['msn']: dict(r, through=doc['through']) for r in doc['aircraft']}


def forecast_block(r):
    cells = ''
    for h in (7, 14, 30):
        p = r[f'probability_{h}d']
        value = f'{p:.0%}' if p is not None else '—'
        cells += f'<div><dt>Next {h} days</dt><dd>{value}</dd></div>'
    return f"""<section class="proof outlook"><h2>Delivery probability</h2><dl>{cells}</dl>
    <p>Experimental · {r['through']} · {r['age']} days since first flight · {r['peers']} peers.
    A dash means limited evidence or a withheld window. These estimates concern reported delivery only.</p>
    <a href="/delivery-probability/#backtest">Method and backtest →</a> ·
    <a href="/delivery-probability/#alerts">Proposed alerts →</a></section>"""


def install(root):
    pages = list((root / 'airframes').glob('*/*/index.html'))
    if not pages:
        return
    css = (HERE / 'airframe-detail.css').read_bytes()
    name = 'airframe-' + sha256(css).hexdigest()[:12] + '.css'
    (root / name).write_bytes(css)
    plan = (HERE.parent / 'site/layouts/partials/airframe-plan.html').read_text()
    plan = plan[plan.index('<svg'):]
    predictions = forecasts(root)
    models = reported_models(root)
    index = events(root)
    context = airbus_checks.checks(root, index, pages, ARTICLE)
    registry = airbus_checks.load_registry()
    reports = json.loads((HERE.parent / 'data/reference/airbus_bridges.json').read_text())
    live_sites = set()
    for path in root.glob('*/data/aircraft.json'):
        meta = json.loads(path.read_text()).get('meta', {})
        if meta.get('tier') == 'subscriber' and not meta.get('cutoff'):
            live_sites.add(path.parents[1].name)
    count = 0
    for page in pages:
        original = page.read_text()
        # Supplementary live lookups must never enrich delayed bundles.
        sites = {link.split('/')[3] for _, _, link, _, _, _, _ in ARTICLE.findall(original) if link}
        live = bool(sites) and sites <= live_sites
        updated = render(original, index, plan, f'<link rel="stylesheet" href="/{name}">',
                         models, context, registry if live else {}, reports if live else ())
        if original != updated:
            if page.parent.parent.name == 'airbus':
                msn = page.parent.name
                block = forecast_block(predictions[msn]) if msn in predictions else ''
                if msn == '2136' and 'F-WWYZ' in original:
                    block += ('<p class="note">Serial correction · The Toulouse first-flight report '
                              'listed 13085. The <a href="https://philsairlinefleetnews.co.uk/2026/12/11/airline-fleet-news-11th-december-2026">'
                              'OD-MEH delivery report</a> identifies this A330 as MSN 2136.</p>')
                marker = '<section class="proof" aria-label="Identity evidence">'
                updated = updated.replace(marker, block + marker, 1)
            page.write_text(updated)
            count += 1
    print(f'Rendered {count} of {len(pages)} airframe profiles')
