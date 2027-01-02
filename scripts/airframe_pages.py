"""Generate Hugo content and support older, already-rendered Pages bundles."""
import json
import re
import shutil
import sqlite3
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from html import escape
from pathlib import Path

if __package__:
    from .processing.airframes import ROOT, daily_rows, legacy_rows, rebuild, registry_references, resolve
else:
    from processing.airframes import ROOT, daily_rows, legacy_rows, rebuild, registry_references, resolve

ORIGIN = "https://airframe-flow.com/"
NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"


def link_page(path, links):
    if not path.is_file():
        return
    html = path.read_text()
    if 'aria-label="Airframe history"' in html:
        return
    block = '<nav aria-label="Airframe history" class="wrap"><p>' + " · ".join(links) + "</p></nav>"
    html = re.sub(r"<main\b[^>]*>", lambda m: m[0] + block, html, count=1)
    path.write_text(html)


def pages(root, rows):
    groups = defaultdict(list)
    backlinks = defaultdict(set)
    for make, msn, day, site, addr, reg, call, source in rows:
        groups[make, msn].append((day, site, addr, reg, call, source))
    index = []
    for (make, msn), history in groups.items():
        name = f"{make.capitalize()} MSN {msn}"
        route = f"airframes/{make}/{msn.lower()}/"
        aliases = sorted({v for row in history for v in row[2:5] if v})
        index.append(f'<li><a href="{make}/{msn.lower()}/">{name}</a> · '
                     + escape(" · ".join(aliases)) + "</li>")
        body = ['<p><a href="../../">All airframes</a></p>',
                '<p>Dates are observed UTC days. Gaps indicate missing or unresolved evidence. '
                'An address record may also include other aircraft.</p>']
        days = defaultdict(set)
        for day, site, addr, reg, call, source in history:
            days[day, site, addr, reg, source].add(call)
        for (day, site, addr, reg, source), calls in days.items():
            path = root / site / "aircraft" / addr / "index.html"
            label = f"{site.title()} · {addr.upper()}"
            if path.exists():
                backlinks[path].add(f'<a href="../../../{route}">{name}</a>')
                label = f'<a href="../../../{site}/aircraft/{addr}/">{label}</a>'
            citation = escape(source)
            if re.fullmatch(r"https?://\S+", source):
                citation = f'<a href="{citation}">Source</a>'
            body.append(f'<article><h2>{day} · {escape(reg or "Registration unknown")}</h2>'
                        f'<p>ICAO24 · {label}</p><p>Callsigns · '
                        f'{escape(", ".join(sorted(calls)) or "Unknown")}</p>'
                        f'<small>{citation}</small></article>')
        yield route, name, "".join(body)
    for path, links in backlinks.items():
        link_page(path, sorted(links))
    for directory in root.glob("*/aircraft/index.html"):
        link_page(directory, ['<a href="../../airframes/">Browse by manufacturer and MSN</a>'])
    yield "airframes/", "Airframe history", (
        "<p>Search this page by manufacturer, serial number, registration, ICAO24 or callsign. "
        "Only dated matches with supporting evidence are included.</p><ul>"
        + "".join(index) + "</ul>" if index else "<p>No resolved airframes in this release.</p>")


def compare_registry(history, database):
    """Report differences, never fill publication gaps with private registry rows."""
    published = {(make, msn, site) for make, msn, _, site, *_ in history}
    if not database.is_file():
        return
    db = sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)
    try:
        resolved = set(db.execute("SELECT DISTINCT manufacturer, msn, site FROM history"))
    finally:
        db.close()
    for site in sorted({s for _, _, s in resolved | published}):
        expected = {key for key in resolved if key[2] == site}
        actual = {key for key in published if key[2] == site}
        print(f"MSN {site}: {len(actual)} published, {len(expected)} in refill, "
              f"{len(expected - actual)} missing, {len(actual - expected)} additional")
    missing = {key[:2] for key in resolved} - {key[:2] for key in published}
    print(f"MSN subscriber: {len({key[:2] for key in published})} distinct profiles, "
          f"{len(missing)} refill identities absent")


def build(root, tier=None):
    if not tier and (root / "airframes/index.html").exists():
        return  # Native Hugo edition already has its routes and sitemap.
    references = json.loads((ROOT / "data/reference/identity.json").read_text())["aircraft"]
    if tier:
        references.extend(registry_references(ROOT / "data/assembly/msn/current.sqlite"))
    rows = []
    for path in sorted(root.glob("*/data/aircraft.json")):
        site = path.parents[1].name
        if not re.fullmatch("[a-z0-9-]+", site):
            continue
        if tier:
            if __package__:
                from .processing.siteconfig import load_site
            else:
                from processing.siteconfig import load_site
            meta = json.loads(path.read_text())["meta"]
            if meta["tier"] != tier or (tier == "public" and not meta["cutoff"]):
                raise ValueError(f"Incorrect tier for {site}")
            observations = daily_rows(load_site(site).build_daily, meta["cutoff"])
        else:
            observations = legacy_rows(path.parent)
        rows.extend(resolve(site, path.parent, observations, references))

    if tier:
        work = ROOT / "data/sites/portal" / tier
        content = work / "content"
        if content.exists():
            shutil.rmtree(content)
        shutil.copytree(ROOT / "site/portal-content", content)
        database = work / "airframes.sqlite"
    else:
        database = ":memory:"
        sitemap = root / "sitemap.xml"
        if not sitemap.exists() or not rows:
            return
        tree = ET.parse(sitemap)
    db = sqlite3.connect(database)
    try:
        history = rebuild(db, rows)
    finally:
        db.close()
    print(f"Airframes: {len(history)} dated identity rows")
    if tier == "subscriber":
        compare_registry(history, ROOT / "data/assembly/msn/current.sqlite")
    for route, title, body in pages(root, history):
        if tier:
            target = content / route / ("_index.md" if route == "airframes/" else "index.md")
            front = dict(title=title, layout="history", type="airframes",
                         description=f"{title} · dated registrations, addresses and callsigns")
            html = json.dumps(dict(front, history_html=body)) + "\n"
        else:
            target = root / route / "index.html"
            url = ORIGIN + route
            html = ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
                    '<meta name="viewport" content="width=device-width, initial-scale=1">'
                    f'<title>{title} | Airframe Flow</title><link rel="canonical" href="{url}">'
                    '<style>body{font:1rem/1.6 system-ui;color:#142941;max-width:52rem;'
                    'margin:2rem auto;padding:0 1rem;overflow-wrap:anywhere}a{color:#075b85}'
                    'article,li{border-top:1px solid #ccd7df;padding:.7rem 0}ul{list-style:none;'
                    'padding:0}h2{font-size:1.15rem}</style></head>'
                    f'<body><a href="/">Airframe Flow</a><main><h1>{title}</h1>{body}</main></body></html>')
            ET.SubElement(ET.SubElement(tree.getroot(), NS + "url"), NS + "loc").text = url
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(html)
    if not tier:
        ET.register_namespace("", NS[1:-1])
        tree.write(sitemap, encoding="utf-8", xml_declaration=True)
        link_page(root / "index.html", ['<a href="airframes/">Airframe history by MSN</a>'])


if __name__ == "__main__":
    tier = sys.argv[1]
    if tier not in ("public", "subscriber"):
        raise SystemExit("Expected public or subscriber")
    build(ROOT / "dist" / tier, tier)
