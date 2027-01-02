"""Public Airbus evidence ledger. A revision records a detection, never a decision."""
from collections import defaultdict
from datetime import datetime
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import re
import shutil

BASE = 'https://airframe-flow.com/evidence/'
HERE = Path(__file__).parent


def identifier(key):
    return 'AF-' + sha256(('airbus/' + key).encode()).hexdigest()[:16].upper()


def path(key, revision):
    return f'evidence/{identifier(key)}/v{revision}/'


def preserve(previous, data):
    state = data['revision_state']
    old = previous.get('revision_state', {})
    if previous['delayed'] != data['delayed']:
        if 'archive' in old:
            raise ValueError('Review evidence archive before changing publication tier')
        old = {}
    if 'archive' in old:
        archive = {k: list(v) for k, v in old['archive'].items()}
    else:
        archive = {}
        # Bootstrap versions still documented by pre-ledger correction emails.
        if old:
            for batch in previous.get('revisions', []):
                for row in batch['rows']:
                    if row['before']:
                        archive.setdefault(row['key'], []).append(row['before'])
    for key, before in old.get('known', {}).items():
        after = state['known'][key]
        if before != after:
            if after['seen'] <= before['seen']:
                raise ValueError('Evidence timestamps must advance')
            archive.setdefault(key, []).append(before)
    state['archive'] = archive


def events(state):
    seen = set()
    for key, last in sorted(state['known'].items()):
        ref = identifier(key)
        if ref in seen:
            raise ValueError('Duplicate evidence ID')
        seen.add(ref)
        prior = None
        for revision, record in enumerate([*state['archive'].get(key, []), last], 1):
            day, msn, site, reg, destination = record['value']
            if not re.fullmatch('[0-9]+', msn):
                raise ValueError('Invalid serial')
            stamp = datetime.fromisoformat(record['seen'])
            if stamp.utcoffset() is None or stamp.utcoffset().total_seconds() or (prior and stamp <= prior):
                raise ValueError('Invalid evidence chronology')
            prior = stamp
            flight = key.startswith('anomaly/')
            correction = ''
            if key == 'anomaly/toulouse/2026-10-15/F-WWYZ' and msn == '2136' and reg == 'OD-MEH':
                correction = 'Source lists 13085. The 11 Dec 2026 OD-MEH delivery report identifies 2136.'
            yield dict(review_note=correction, id=ref, revision=revision, url=BASE + f'{ref}/v{revision}/',
                       supersedes=revision-1 or None, detected_at=record['seen'], event_date=day,
                       event='First flight' if flight else 'Delivery', manufacturer='Airbus',
                       msn=msn, registration=reg, test_registration=key.split('/')[-1] if flight else '',
                       site=site, destination=destination, source='Phil’s Airline Fleet News',
                       source_url=record.get('source_url'))


def fields(e):
    return [('Reported event', e['event_date']), ('Detected by Airframe Flow (UTC)', e['detected_at'][:19].replace('T', ' ')),
            ('Airbus MSN', e['msn']), ('Registration', e['registration']),
            ('Test registration', e['test_registration']), ('Site', e['site'].title()),
            ('Destination', e['destination'])]


def pdf(target, e):
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.lib.pagesizes import A4
    c = Canvas(str(target), pagesize=A4, invariant=1)
    c.setTitle(e['id'] + ' v' + str(e['revision']))
    c.setFillColorRGB(.04, .15, .25)
    c.rect(0, 674, 596, 170, fill=1, stroke=0)
    c.setFillColorRGB(.55, .94, .87)
    c.setFont('Helvetica-Bold', 12)
    c.drawString(44, 794, 'AIRFRAME FLOW   /   EVIDENCE')
    c.setFillColorRGB(1, 1, 1)
    c.setFontSize(25)
    c.drawString(44, 742, e['event'] + ' report')
    c.setFontSize(13)
    c.drawString(44, 706, f"{e['id']}   /   Version {e['revision']}")
    c.setFillColorRGB(.04, .15, .25)
    y = 620
    for name, value in fields(e) + [('Source', e['source'])]:
        if value:
            c.setFont('Helvetica', 12)
            c.drawString(44, y, name)
            c.setFont('Helvetica-Bold', 12)
            c.drawString(270, y, value)
            y -= 42
    c.setFont('Helvetica', 11)
    if e['review_note']:
        c.drawString(44, 230, e['review_note'])
    c.drawString(44, 195, 'This report alone cannot establish acceptance, title transfer or financing.')
    c.drawString(44, 165, 'Cite this version and check the history for later corrections.')
    for y, url in [(125, e['url']), (98, BASE + e['id'] + '/')]:
        c.drawString(44, y, url)
        c.linkURL(url, (44, y-3, 550, y+13))
    c.save()


def write(folder, title, body):
    folder.mkdir(parents=True, exist_ok=True)
    (folder/'index.html').write_text(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">
<title>{escape(title)} · Airframe Flow</title><link rel="stylesheet" href="/evidence/style.css">
<script defer src="/evidence/tools.js"></script></head><body class="ledger"><main>
<nav><a href="/">AIRFRAME FLOW</a><a href="/airframes/">Airframes</a><a href="/evidence/">Evidence</a></nav>
{body}<footer>Phil’s Airline Fleet News · Reported events alone cannot confirm acceptance, title transfer or financing.</footer>
</main></body></html>""")


def actions(e):
    url = e['url']
    return f"""<div class="ev-actions"><button type="button" data-cite="{url}">Copy reference</button>
<a href="/evidence/{e['id']}/">History</a><a href="{url}record.json" download>JSON</a>
<a href="{url}record.pdf" download>PDF</a></div>"""


def install(root):
    source = root/'newsletter.json'
    if not source.exists():
        return
    state = json.loads(source.read_text()).get('revision_state')
    if not state or 'archive' not in state:
        return
    folder = root/'evidence'
    folder.mkdir(exist_ok=True)
    for name in ('style.css', 'tools.js'):
        shutil.copyfile(HERE/('evidence-' + name), folder/name)
    rows = list(events(state))
    timeline = defaultdict(list)
    by_msn = defaultdict(list)
    for e in rows:
        timeline[e['id']].append(e)
        target = folder/e['id']/f"v{e['revision']}"
        title = f"{e['event']} · Airbus MSN {e['msn']}"
        table = ''.join(f'<div><dt>{k}</dt><dd>{escape(v)}</dd></div>' for k,v in fields(e) if v)
        link = e['source_url']
        article = (f'<a href="{escape(link)}">Source article ↗</a>' if link and
                   re.fullmatch(r'https://philsairlinefleetnews\.co\.uk/[a-zA-Z0-9/_-]+', link) else '')
        write(target, title, f"""<header>{e['id']} · VERSION {e['revision']}<h1>{title}</h1>
Pinned snapshot · Check history for later corrections.</header>
<section>{actions(e)}<dl>{table}</dl>{escape(e['review_note'])} {article}</section>""")
        (target/'record.json').write_text(json.dumps(e, sort_keys=True, indent=2))
        pdf(target/'record.pdf', e)
    (folder/'index.json').write_text(json.dumps({'schema': 1, 'versions': rows}, sort_keys=True))
    cards = []
    for ref, versions in timeline.items():
        last = versions[-1]
        if ref in state.get('inactive', []):
            status = 'Absent or ambiguous in latest feed'
        else:
            status = 'Latest report'
            by_msn[last['msn']].append(last)
        entries = []
        for e in reversed(versions):
            text = escape(' · '.join(filter(None, [e['event'], 'MSN '+e['msn'], e['registration'],
                                                 e['test_registration'], e['site'].title(), e['destination']])))
            row = f"""<article data-ref="{ref}" data-time="{e['detected_at']}"><a href="{e['url']}">
<strong>{text}</strong><br>Event {e['event_date']} · Detected {e['detected_at'][:19].replace('T',' ')} UTC
<br>{ref} · v{e['revision']}</a></article>"""
            entries.append(row)
            cards.append((e['detected_at'], row))
        write(folder/ref, ref, f'<header>REVISION HISTORY<h1>{ref}</h1>{status}</header>' + ''.join(entries))
    write(folder, 'Evidence', """<header>AIRBUS / REPORT ARCHIVE<h1>Evidence</h1>
Find the last version recorded by a given time. Tracking starts with the first saved edition.</header>
<section><form><label>Search<input type="search" placeholder="MSN, registration or ID"></label>
<label>As known at (UTC)<input type="datetime-local" step="1"></label>
<button type="reset">Latest</button></form>
<p aria-live="polite"></p><a href="index.json">All versions · JSON</a></section>""" +
          ''.join(row for _,row in sorted(cards, reverse=True)))
    for msn, items in by_msn.items():
        page = root/'airframes/airbus'/msn/'index.html'
        if not page.exists():
            continue
        block = ''.join(f"""<div class="ev-row"><div><a href="{e['url']}">{e['event']} · {e['event_date']}</a>
<br><small>{e['id']} · v{e['revision']}</small></div>{actions(e)}</div>""" for e in items)
        marker = '<div class="line"><h2>Identity history'
        html = page.read_text().replace(marker, '<section class="ev-panel"><h2>Report evidence</h2>' +
                                        block + '</section>' + marker, 1)
        page.write_text(html.replace('</head>', '<link rel="stylesheet" href="/evidence/style.css">'
                                    '<script defer src="/evidence/tools.js"></script></head>', 1))
    directory = root/'airframes/index.html'
    if directory.exists():
        directory.write_text(directory.read_text().replace('← Production monitor</a>',
            '← Production monitor</a> &nbsp; <a href="/evidence/">Evidence archive →</a>', 1))
    print(f'Published {len(rows)} evidence versions across {len(timeline)} reports')
