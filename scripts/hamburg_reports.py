"""Serve the edition's fleet reports until the publisher ships EDHI observations."""
from collections import defaultdict
from datetime import date
from html import escape
import json
import re


def report_pages(root):
    if (root / 'hamburg/index.html').exists():
        return {}
    data = root / 'toulouse/data'
    source = data / 'reference/phils/deliveries.json'
    edition = data / 'aircraft.json'
    if not source.exists() or not edition.exists():
        return {}
    meta = json.loads(edition.read_text()).get('meta', {})
    cutoff = meta.get('cutoff')
    if not cutoff and meta.get('tier') != 'subscriber':
        return {}
    feed = json.loads(source.read_text())
    events = {}
    for key, label in [('first_flights', 'First flight'), ('deliveries', 'Delivery')]:
        for row in feed.get(key, []):
            if row.get('site') != 'hamburg':
                continue
            msn, day = str(row.get('msn') or ''), row.get('date')
            url = row.get('source_url') or ''
            if (not re.fullmatch('[0-9]+', msn) or not day or (cutoff and day >= cutoff)
                    or not url.startswith('https://philsairlinefleetnews.co.uk/')):
                continue
            reg = row.get('test_registration') if key == 'first_flights' else row.get('registration')
            events[day, msn, label] = (reg or '—', row.get('airline') or '—', url)
    if not events:
        return {}
    months = defaultdict(list)
    for day, msn, label in sorted(events, reverse=True):
        reg, customer, url = events[day, msn, label]
        serial = f'MSN {msn}'
        if (root / 'airframes/airbus' / msn / 'index.html').is_file():
            serial = f'<a href="/airframes/airbus/{msn}/">{serial}</a>'
        months[day[:7]].append(
            f'<li><time datetime="{day}">{date.fromisoformat(day):%d %b}</time>'
            f'<span>{serial}</span><span>{escape(reg)}</span><span>{escape(customer)}</span>'
            f'<a href="{escape(url)}">{label} ↗</a></li>')
    cards = ''
    for label in ('First flight', 'Delivery'):
        count = len({msn for _, msn, kind in events if kind == label})
        cards += f'<section><h2>{label} reports</h2><strong>{count} aircraft</strong></section>'
    cards += '<p>Source · Phil’s Airline Fleet News. Select an event to read its source. These reports do not establish contractual acceptance.</p>'
    for i, (month, rows) in enumerate(months.items()):
        title = date.fromisoformat(month + '-01').strftime('%B %Y')
        cards += (f'<details{" open" if not i else ""}><summary>{title} · {len(rows)} reports</summary>'
                  f'<ul>{"".join(rows)}</ul></details>')
    start, end = (date.fromisoformat(f(events)[0]) for f in (min, max))
    intro = f'EDHI · Reported activity from {start:%d %b %Y} to {end:%d %b %Y}. Local ADS-B observations are not included in this edition.'
    return {'hamburg': ('Hamburg-Finkenwerder', intro, cards)}
