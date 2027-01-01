"""Enhance the staged MSN index, including already-built Hugo editions."""
from collections import Counter
from datetime import date
from html import escape, unescape
from pathlib import Path
import re

HERE = Path(__file__).parent
LINK = re.compile(r'<li><a href="?([a-z0-9-]+/[a-z0-9-]+/)"?>([^<]+)</a>(.*?)</li>', re.S)
OBS = re.compile(r'<article>\s*<h2>([0-9-]{10}) · ([^<]+)</h2>\s*'
                 r'<p>ICAO24 · (?:<a [^>]+>)?([^<]+) · ([A-Fa-f0-9]{6})(?:</a>)?</p>')


def record(folder, link):
    path, title, aliases = link
    maker, msn, _ = path.split('/')
    page = folder / path / 'index.html'
    text = page.read_text() if page.is_file() else ''
    # Several sources may support one dated observation.
    evidence = sorted(set(OBS.findall(text)), reverse=True)
    sites = sorted({unescape(row[2]) for row in evidence})
    regs = list(dict.fromkeys(unescape(row[1]) for row in evidence
                             if row[1] != 'Registration unknown'))
    day = evidence[0][0] if evidence else ''
    stamp = date.fromisoformat(day).strftime('%d %b %Y') if day else '—'
    labels = ' · '.join(escape(r) for r in regs[:2])
    if len(regs) > 2:
        labels += f' +{len(regs)-2}'
    if not evidence:
        labels = escape(unescape(aliases).strip(' ·'))
    address = evidence[0][3].upper() if evidence else '—'
    name = maker.capitalize()
    search = escape(unescape(title + ' ' + aliases))
    locations = escape(' · '.join(sites))
    row = f'''<a href="{path}" data-maker="{name}" data-search="{search}"
        data-many="{int(len(regs)>1)}" data-sites="{escape('|'.join(sites))}">
      <span>{name} <b>MSN {msn.upper()}</b></span>
      <span class="regs">{labels or '—'}</span>
      <span class="hex">{address}</span><span class="locations">{locations or '—'}</span>
      <time>{stamp}</time><span aria-hidden="true">→</span></a>'''
    return day, name, sites, row


def install(root):
    folder = root / 'airframes'
    page = folder / 'index.html'
    if not page.is_file():
        return
    source = page.read_text()
    block = re.search(r'<h1>Airframe history</h1>\s*<p>.*?</p>\s*<ul>(.*?)</ul>', source, re.S)
    if not block:
        return
    links = LINK.findall(block[1])
    if not links or len(links) != block[1].count('<li>'):
        return  # Keep the entire static list on unfamiliar markup.
    records = sorted((record(folder, link) for link in links), key=lambda r: r[0], reverse=True)
    counts = Counter(r[1] for r in records)
    makers = ''.join(f'<option value="{name}">{name} ({n})</option>'
                     for name, n in sorted(counts.items()))
    sites = sorted({site for r in records for site in r[2]})
    options = ''.join(f'<option>{escape(site)}</option>' for site in sites)
    plan = (HERE.parent / 'site/layouts/partials/airframe-plan.html').read_text()
    plan = plan[plan.index('<svg'):]
    body = f'''<div id="registry">
      <header><div><a href="/">← Production monitor</a><h1>Airframe history</h1>
        <p>{len(records):,} airframes &nbsp;·&nbsp; {len(counts)} manufacturers &nbsp;·&nbsp; {len(sites)} sites</p>
      </div>{plan}</header>
      <div class="tools" hidden>
        <input type="search" aria-label="Search serial number, registration, ICAO24 or callsign"
          placeholder="MSN, registration, ICAO24 or callsign" autocomplete="off">
        <select aria-label="Manufacturer" name="maker"><option value="">All manufacturers</option>{makers}</select>
        <select aria-label="Site" name="site"><option value="">All sites</option>{options}</select>
        <label><input type="checkbox" name="multiple"> Multiple registrations</label>
        <button type="button" class="reset">Reset</button>
      </div>
      <div class="status"><strong role="status">{len(records)} airframes</strong>
        <span>Latest observation first · UTC</span></div>
      <div class="columns" aria-hidden="true"><span>Airframe</span><span>Registrations</span>
        <span>Last ICAO24</span><span>Sites</span><span>Last observed</span></div>
      <div class="records">{''.join(r[3] for r in records)}</div>
      <p class="empty" hidden>No matches. Check the identifier or reset the filters.</p>
      <nav hidden aria-label="Airframe directory pages"><button type="button">← Previous</button>
        <span></span><button type="button">Next →</button></nav>
      <p class="source">Dates reflect observed activity. Open an airframe for dated callsigns, addresses and sources.</p>
    </div>'''
    source = source[:block.start()] + body + source[block.end():]
    css = (HERE / 'directory.css').read_text()
    js = (HERE / 'directory.js').read_text()
    page.write_text(source.replace('</head>', f'<style>{css}</style></head>', 1)
                    .replace('</body>', f'<script>{js}</script></body>', 1))
