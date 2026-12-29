"""Add public access pages to the rolling release before sitemap validation."""
import re
from xml.etree import ElementTree as ET

EMAIL = "alex@girard-davila.net"
LINKS = '<a href="/pricing/">Pricing</a> <a href="/contact/">Contact</a>'
AIRPORT_CODES = {"toulouse": "LFBO", "mirabel": "CYMX", "mobile": "KBFM"}
PRIMARY = re.compile(r'<nav\b[^>]*\bid="?site-nav"?[^>]*>(.*?)</nav>', re.S)
SAMPLE = '<a href="/#sample">Free sample</a>'


def navigation(portal):
    """Use only the airports actually linked by the published portal."""
    match = PRIMARY.search(portal)
    airports = []
    if match:
        for slug, label in re.findall(r'<a href="?/([\w-]+)/"?>([^<]+)</a>', match[1]):
            code = AIRPORT_CODES.get(slug)
            badge = f'<small>{code}</small>' if code else ''
            airports.append(f'<a href="/{slug}/">{label}{badge}</a>')
    group = ('<span class="airport-links" role="group" aria-label="Airports">'
             + ''.join(airports) + '</span>') if airports else ''
    return group + '<span class="business-links">' + LINKS + '</span>' + SAMPLE


PAGES = {
    "pricing": ("Pricing", "Explore public data for free or request a quote for a specific fleet.",
                f"""<section><h2>Public access</h2><strong>€0</strong>
<ul><li>Delivery monitor and forecasts</li><li>Airport maps and aircraft histories</li>
<li>Weekly briefing and alerts</li></ul><a href="/#monitor">Explore the monitor →</a></section>
<section><h2>Custom research</h2><strong>By quotation</strong>
<ul><li>Aircraft or portfolio watchlists</li><li>Programme and site comparisons</li>
<li>Reporting frequency agreed with you</li></ul>
<a href="/contact/">Request a quote →</a></section>"""),
    "contact": ("Contact", "Reach Alexandre Girard directly about Airframe Flow.",
                f"""<section><h2>Research enquiries</h2>
<p>Include the aircraft registrations or programmes, sites and reporting frequency you need.</p>
<a href="mailto:{EMAIL}?subject=Airframe%20Flow%20research">Discuss coverage →</a></section>
<section><h2>Data corrections</h2><p>Send the page URL, observation date and a supporting source.</p>
<a href="mailto:{EMAIL}?subject=Airframe%20Flow%20correction">Report an issue →</a></section>
<p>Email <a href="mailto:{EMAIL}">{EMAIL}</a></p>"""),
}
STYLE = """
*{box-sizing:border-box}body{margin:0;background:#f4f7fc;color:#12233f;font:17px/1.55 system-ui}
header,footer{background:white}main,footer div{width:min(94%,960px);margin:auto}
footer div{display:flex;align-items:center;gap:1rem;padding:1.2rem 0;flex-wrap:wrap}
a{color:#2044ad;font-weight:650;text-underline-offset:4px}nav a{text-decoration:none}
header>div{display:flex;align-items:center;gap:12px;flex-wrap:wrap;width:min(94%,1180px);margin:auto;padding:12px 0}
header .site-nav{display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:14px}
header>div>a{margin-right:auto;text-decoration:none;font-size:1.2rem;color:#12233f}a:hover,[aria-current]{text-decoration:underline}
main{padding:clamp(2rem,6vw,5rem) 0}h1{font-size:clamp(2.4rem,6vw,4rem);line-height:1;margin:0}
article{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,320px),1fr));gap:20px;margin-top:2rem}
section{display:flex;flex-direction:column;background:white;border:1px solid #d5deed;border-radius:12px;padding:clamp(18px,3vw,34px)}
h2{font-size:1.25rem;margin:0}strong{font-size:1.8rem;color:#2044ad}ul{padding-left:20px}
section>a{margin-top:auto;padding-top:1rem}article>p{grid-column:1/-1;overflow-wrap:anywhere}
"""


def install(root, base, tag):
    sitemap = root / "sitemap.xml"
    tree = ET.parse(sitemap)
    menu = navigation((root / "index.html").read_text())
    for slug, (title, intro, cards) in PAGES.items():
        url = base + slug + "/"
        folder = root / slug
        folder.mkdir(exist_ok=True)
        nav = menu.replace(f'href="/{slug}/"', f'aria-current="page" href="/{slug}/"')
        (folder / "index.html").write_text(f"""<!doctype html><html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} | Airframe Flow</title><link rel="canonical" href="{url}">
<meta name="description" content="{intro}"><style>{STYLE}</style><link rel="stylesheet" href="/reports-v1.css"></head>
<body><header><div><a href="/">Airframe Flow</a><nav class="site-nav" aria-label="Primary">{nav}</nav></div></header>
<main><h1>{title}</h1><p>{intro}</p><article>{cards}</article></main>
<footer><div><a href="/toulouse/methodology/">Methodology</a>
<a href="/privacy/">Privacy</a></div></footer></body></html>""")
        entry = ET.SubElement(tree.getroot(), tag + "url")
        ET.SubElement(entry, tag + "loc").text = url
    tree.write(sitemap, encoding="utf-8", xml_declaration=True)
    for page in root.rglob("index.html"):
        source = page.read_text()
        if page.parent in (root, root / "radar-demo"):
            source = PRIMARY.sub(lambda m: m[0].split(">", 1)[0] + ">" + menu + "</nav>", source)
            if page.parent == root and not PRIMARY.search(source):
                source = source.replace("</nav>", LINKS + "</nav>", 1)
        if 'site-footer' in source:
            source = source.replace('</footer>', f'<div class="wrap" style="padding-block:1rem">{LINKS}</div></footer>')
        page.write_text(source)
