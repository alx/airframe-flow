"""Add public access pages to the rolling release before sitemap validation."""
import re
from pathlib import Path

if __package__:
    from . import pages_blog
    from .customer_pages import pages, team_links
else:
    import pages_blog
    from customer_pages import pages, team_links

from xml.etree import ElementTree as ET

CONTACT_TOPICS = (
    ("sales", "Pricing and quotes", "Tell us which aircraft, programmes or sites you want to monitor and how often you need updates."),
    ("research", "Research enquiries", "Ask about our methods, historical coverage or a specific aircraft movement."),
    ("corrections", "Data corrections", "Send the page link, observation date and a supporting source so we can check the record."),
    ("press", "Press enquiries", "Share your publication, the question you’re covering and your deadline."),
)


def contact_cards():
    cards = []
    for topic, title, description in CONTACT_TOPICS:
        address = f"{topic}@airframe-flow.com"
        cards.append(f'<section><h2>{title}</h2><p>{description}</p>'
                     f'<a href="mailto:{address}">{address}</a></section>')
    cards.append('<p>For anything else, email us at '
                 '<a href="mailto:contact@airframe-flow.com">contact@airframe-flow.com</a>.</p>')
    return "".join(cards)



LINKS = '<a href="/blog/">Blog</a> <a href="/pricing/">Pricing</a> <a href="/contact/">Contact</a>'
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
            badge = f' <small>{code}</small>' if code else ''
            airports.append(f'<a href="/{slug}/">{label}{badge}</a>')
    group = ('<span class="airport-links" role="group" aria-label="Airports">'
             + ' '.join(airports) + '</span>') if airports else ''
    teams = '<details class="teams"><summary>For teams</summary><div>' + team_links() + '</div></details>'
    return group + '<div class="business-links">' + teams + LINKS + '</div>' + SAMPLE


PAGES = {
    "pricing": ("Pricing", "Explore public data for free or request a quote for a specific fleet.",
                f"""<section><h2>Public access</h2><strong>€0</strong>
<ul><li>Delivery monitor and forecasts</li><li>Airport maps and aircraft histories</li>
<li>Weekly briefing and alerts</li></ul><a href="/#monitor">Explore the monitor →</a></section>
<section><h2>Custom research</h2><strong>By quotation</strong>
<ul><li>Aircraft or portfolio watchlists</li><li>Programme and site comparisons</li>
<li>Reporting frequency agreed with you</li></ul>
<a href="/contact/">Request a quote →</a></section>"""),
    "contact": ("Contact the Airframe Flow team",
                "Choose the topic that best matches your question.", contact_cards()),
}
PAGES.update(pages())
PAGES.update(pages_blog.pages())
NAV_STYLE = '<style>' + Path(__file__).with_name("portal_nav.css").read_text() + '</style>'
TOGGLE = """<script>
const toggle = document.querySelector('.access-toggle');
const menu = document.getElementById('access-menu');
menu.classList.add('enhanced');
toggle.addEventListener('click', () => {
  toggle.setAttribute('aria-expanded', menu.classList.toggle('is-open'));
});
</script>"""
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
article>section{display:flex;flex-direction:column;background:white;border:1px solid #d5deed;border-radius:12px;padding:clamp(18px,3vw,34px)}
h2{font-size:1.25rem;margin:0}article strong{font-size:1.8rem;color:#2044ad}ul{padding-left:20px}
.byline{font-size:.875rem;font-weight:600;color:#126471;margin:0 0 1rem}
.story{line-height:1.7}.story p{max-width:70ch;margin:0 0 1em}
article>section>a{overflow-wrap:anywhere;margin-top:auto;padding-top:1rem}article>p{grid-column:1/-1;overflow-wrap:anywhere}
.decision h2{font-size:1.55rem;line-height:1.22}.decision p{margin:16px 0 0}
.scenario{background:#102e50;color:white;border:none}
.scenario h2{color:#92e3ed;font-size:14px;text-transform:uppercase;letter-spacing:.08em}
.scenario label{margin-top:20px;display:grid;grid-template-columns:1fr auto;font-size:15px;gap:5px}
.scenario input{grid-row:2;grid-column:1/-1;width:100%;margin:0;accent-color:#7cdeef;height:28px}
.scenario span{font-weight:700;font-variant-numeric:tabular-nums}
.scenario p{margin:20px 0 0;padding-top:15px;border-top:1px solid #476180}
.scenario output{font-size:2rem;font-weight:700}.scenario small{color:#cee1ef}
.next-step{margin:0;font-size:15px}main h1{font-size:clamp(2rem,5vw,3.4rem);line-height:1.12}
@media(max-width:550px){main{width:90%}article{gap:14px;margin-top:18px}}

"""


def install(root, base, tag):
    sitemap = root / "sitemap.xml"
    tree = ET.parse(sitemap)
    menu = navigation((root / "index.html").read_text())
    for slug, (title, intro, cards) in PAGES.items():
        url = base + slug + "/"
        folder = root / slug
        folder.mkdir(parents=True, exist_ok=True)
        if slug.startswith("customers/"):
            legacy = root / folder.name
            legacy.mkdir(exist_ok=True)
            (legacy / "index.html").write_text(f"""<!doctype html><html lang="en"><head>
<meta charset="utf-8"><title>{title} | Airframe Flow</title>
<meta name="robots" content="noindex"><link rel="canonical" href="{url}">
<meta http-equiv="refresh" content="0;url=/{slug}/"></head>
<body><a href="/{slug}/">Continue to {title}</a></body></html>""")
        nav = menu.replace(f'href="/{slug}/"', f'aria-current="page" href="/{slug}/"')
        (folder / "index.html").write_text(f"""<!doctype html><html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} | Airframe Flow</title><link rel="canonical" href="{url}">
<meta name="description" content="{intro}"><style>{STYLE}</style>{NAV_STYLE}</head>
<body><header><div><a href="/">Airframe Flow</a><button type="button" class="access-toggle" aria-expanded="false" aria-controls="access-menu">Menu</button>
<nav id="access-menu" class="site-nav portal-menu access-nav" aria-label="Primary">{nav}</nav></div></header>{TOGGLE}
<main><h1>{title}</h1><p>{intro}</p><article>{cards}</article></main>
<footer><div><a href="/toulouse/methodology/">Methodology</a>
<a href="/privacy/">Privacy</a></div></footer></body></html>""")
        entry = ET.SubElement(tree.getroot(), tag + "url")
        ET.SubElement(entry, tag + "loc").text = url
    tree.write(sitemap, encoding="utf-8", xml_declaration=True)
    for page in root.rglob("index.html"):
        source = page.read_text()
        if page.parent in (root, root / "radar-demo"):
            def replace_menu(match):
                opening = match[0].split(">", 1)[0]
                opening = re.sub(r'class="?site-nav"?', 'class="site-nav portal-menu"', opening)
                return opening + ">" + menu + "</nav>"

            source = PRIMARY.sub(replace_menu, source)
            source = source.replace("</head>", NAV_STYLE + "</head>")
            if page.parent == root and not PRIMARY.search(source):
                source = source.replace("</nav>", LINKS + "</nav>", 1)
        if 'site-footer' in source:
            source = source.replace('</footer>', f'<div class="wrap" style="padding-block:1rem;display:flex;flex-wrap:wrap;gap:16px">{team_links()} {LINKS}</div></footer>')
        page.write_text(source)
