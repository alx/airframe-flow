"""Render dated MSN records after the directory reads the staged Hugo histories."""
from collections import defaultdict
import csv
from datetime import date
from hashlib import sha256
from html import escape, unescape
from pathlib import Path
import re
from urllib.parse import urlsplit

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


def render(html, index, plan, style):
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
    rows = []
    for key in sorted(grouped, reverse=True):
        day, reg, link, site, addr, calls = key
        signals = set()
        if link:
            for call in calls.split(', '):
                signals.update(index.get((link.split('/')[3], day, addr.upper(),
                                          unescape(reg).upper(), unescape(call).upper()), ()))
        types.update(code for code, _ in signals if code)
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
    if len(types) == 1:
        subtitle += ' &nbsp; / &nbsp; ' + escape(next(iter(types)))
    title = body[1]
    result = f'''<div id="msn-profile">
      <header><div><a href="../../">← All airframes</a>
        <h1>{title}</h1><p>{subtitle}</p></div>{plan}</header>
      <dl class="facts"><div><dt>Last observed</dt><dd>{latest}</dd></div>
        <div><dt>Days observed</dt><dd>{len(days)}</dd></div>
        <div><dt>Registrations</dt><dd>{len(regs) or '—'}</dd></div>
        <div><dt>Sites</dt><dd>{len(set(k[3] for k in grouped))}</dd></div></dl>
      <div class="line"><h2>Identity history</h2><span>Newest first · UTC</span></div>
      <ol>{''.join(rows)}</ol>
      <p class="note">Only dated matches are shown. An ICAO24 address may also appear on other aircraft.</p>
    </div>'''
    return (html[:body.start()] + result + html[body.end():]).replace('</head>', style + '</head>', 1)


def install(root):
    pages = list((root / 'airframes').glob('*/*/index.html'))
    if not pages:
        return
    css = (HERE / 'airframe-detail.css').read_bytes()
    name = 'airframe-' + sha256(css).hexdigest()[:12] + '.css'
    (root / name).write_bytes(css)
    plan = (HERE.parent / 'site/layouts/partials/airframe-plan.html').read_text()
    plan = plan[plan.index('<svg'):]
    index = events(root)
    count = 0
    for page in pages:
        original = page.read_text()
        updated = render(original, index, plan, f'<link rel="stylesheet" href="/{name}">')
        if original != updated:
            page.write_text(updated)
            count += 1
    print(f'Rendered {count} of {len(pages)} airframe profiles')
