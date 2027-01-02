"""Consolidate and verify the custom-domain Pages bundle before upload."""
import json
import re
import sys
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path

BASE = "https://airframe-flow.com/"
NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
TAG = "{" + NS + "}"
TITLE = "Airframe Flow | Airbus and Boeing production monitor"
DESCRIPTION = ("Compare daily Airbus test flights and explore Boeing production sites "
               "with ADS-B aircraft maps, test flight histories and delivery forecasts.")


class Head(HTMLParser):
    def __init__(self, path):
        super().__init__()
        self.canonicals = []
        self.noindex = False
        self.feed(path.read_text(encoding="utf-8").split("</head>", 1)[0])

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "link" and values.get("rel") == "canonical":
            self.canonicals.append(values.get("href"))
        if tag == "meta" and values.get("name") in ("robots", "googlebot"):
            if re.search(r"\b(noindex|none)\b", values.get("content", ""), re.I):
                self.noindex = True


def portal_metadata(path):
    html = path.read_text(encoding="utf-8")
    head, end, body = html.partition("</head>")
    if not end:
        raise ValueError("Missing portal head")
    head = re.sub(r"<title>.*?</title>", f"<title>{TITLE}</title>", head, flags=re.S)
    # Hugo minifies attribute quotes and uses both name and property.
    for field, value in (("description", DESCRIPTION), ("og:description", DESCRIPTION),
                         ("twitter:description", DESCRIPTION), ("og:title", TITLE),
                         ("twitter:title", TITLE)):
        pattern = rf'(<meta (?:name|property)="?{field}"? content=)"[^"]*"'
        head = re.sub(pattern, rf'\1"{value}"', head)
    schema = {"@context": "https://schema.org", "@type": "WebSite",
              "name": "Airframe Flow", "url": BASE, "description": DESCRIPTION}
    script = f'<script type="application/ld+json">{json.dumps(schema)}</script>'
    if script not in head:
        head += script
    path.write_text(head + end + body, encoding="utf-8")


def locations(path):
    root = ET.parse(path).getroot()
    if root.tag != TAG + "urlset" or not len(root):
        raise ValueError(f"Expected nonempty sitemap in {path}")
    for entry in root:
        loc = entry.findall(TAG + "loc")
        if entry.tag != TAG + "url" or len(loc) != 1 or not loc[0].text:
            raise ValueError(f"Invalid sitemap entry in {path}")
        yield loc[0].text, entry


def write_llms(root, canonical):
    """Keep the guide short and link only to published pages and files."""
    lines = [
        "# Airframe Flow", "",
        "> Independent research on Airbus deliveries worldwide and aircraft activity "
        "at the published final assembly sites.", "",
        "Distinguish reported deliveries, ADS-B observations and experimental forecasts. "
        "A candidate test flight or first sighting cannot confirm a production milestone or handover. "
        "Gaps in reception can hide activity.", "",
        "Cite the site, observation window and source URL. Use UTC dates and include the "
        "release ID when available. Check coverage before comparing periods. "
        "An aircraft-day counts one observed address once per day for the relevant measure.",
    ]

    def section(title, rows):
        links = [f"- [{label}]({BASE}{path}): {description}"
                 for path, label, description in rows
                 if BASE + path in canonical or (not path.endswith("/") and (root / path).is_file())]
        if links:
            lines.extend(["", "## " + title, "", *links])

    section("Start here", [
        ("delivery-probability/", "Delivery probability", "Conditional estimates and chronological backtest."),
        ("blog/", "Industry blog", "Selected aircraft delivery news and analysis."),
        ("", "Production overview", "Delivery monitor, outlook and forecast coverage."),
        ("toulouse/methodology/", "Methodology", "Classification rules, evidence and limitations."),
        ("toulouse/reference/", "Published figures", "Compare reported figures with observed activity."),
    ])
    for slug, airport in [("toulouse", "Toulouse-Blagnac (LFBO)"),
                          ("mirabel", "Montréal-Mirabel (CYMX)"),
                          ("hamburg", "Hamburg-Finkenwerder (EDHI)"),
                          ("mobile", "Mobile Downtown (KBFM)")]:
        section(airport, [
            (f"{slug}/briefing/", "Industrial briefing", "Changes in observed activity and contributing aircraft."),
            (f"{slug}/aircraft/", "Aircraft directory", "Find individual records and event calendars."),
            (f"{slug}/programmes/", "Programmes", "Compare aircraft families across periods."),
            (f"{slug}/data/", "Data catalogue", "Download formats, definitions and licensing."),
            (f"{slug}/data/release.json", "Release manifest (JSON)", "Snapshot identity and data quality."),
            (f"{slug}/data/economic-brief.json", "Briefing (JSON)", "Time series and comparison windows."),
            (f"{slug}/data/aircraft.json", "Aircraft (JSON)", "Aircraft identities and classification evidence."),
        ])
    section("Customer examples", [
        ("customers/lessors/", "Lessors", "Illustrative rent timing scenarios."),
        ("customers/banks/", "Banks", "Illustrative funding schedules."),
        ("customers/airlines/", "Airlines", "Illustrative backup capacity needs."),
        ("customers/suppliers/", "Suppliers", "Illustrative shipment adjustments."),
    ])
    section("Optional", [
        ("pricing/", "Pricing", "Public access and custom research."),
        ("contact/", "Contact", "Coverage enquiries and corrections."),
        ("sitemap.xml", "Sitemap", "Complete canonical index including aircraft records."),
    ])
    (root / "llms.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def prepare(root):
    portal_metadata(root / "index.html")
    expected = set()
    for page in root.rglob("index.html"):
        head = Head(page)
        if head.noindex:
            continue
        # The optional weekly ZIP catalogue is not a Hugo landing page.
        if page.parent.name == "weekly" and not head.canonicals:
            continue
        url = BASE + page.relative_to(root).as_posix().removesuffix("index.html")
        if head.canonicals != [url]:
            raise ValueError(f"{page}: expected canonical {url}, got {head.canonicals}")
        expected.add(url)

    target = root / "sitemap.xml"
    entries = {}
    for path in [target, *sorted(root.glob("*/sitemap.xml")),
                 *sorted(root.glob("*/aircraft-sitemap.xml"))]:
        for url, entry in locations(path):
            if url not in expected:
                raise ValueError(f"{path}: invalid or missing canonical page {url}")
            if url in entries:
                raise ValueError(f"{path}: duplicate URL {url}")
            entries[url] = entry
    missing = expected - entries.keys()
    if missing:
        raise ValueError(f"{len(missing)} pages missing from sitemaps, including {min(missing)}")
    if len(entries) > 50000:
        raise ValueError("Split the sitemap before exceeding 50,000 URLs")

    ET.register_namespace("", NS)
    combined = ET.Element(TAG + "urlset")
    combined.extend(entries.values())
    ET.ElementTree(combined).write(target, encoding="utf-8", xml_declaration=True)
    if target.stat().st_size > 50 * 1024 * 1024 or [u for u, _ in locations(target)] != list(entries):
        raise ValueError("Invalid combined sitemap")

    write_llms(root, entries)

    robots = root / "robots.txt"
    rules = robots.read_text(encoding="utf-8").splitlines()
    # Remove the old explanatory comment about a separate root aircraft sitemap.
    old_comments = ("# Hugo enumerates", "# (one per airframe)",
                    "# scripts/processing/generate_aircraft_pages.py")
    rules = [line for line in rules if not line.startswith(old_comments)]
    rules = [line for line in rules if not re.match(r"\s*Sitemap\s*:", line, re.I)]
    robots.write_text("\n".join(rules).rstrip() + f"\n\nSitemap: {BASE}sitemap.xml\n",
                      encoding="utf-8")
    print(f"Verified {len(entries)} canonical URLs in {BASE}sitemap.xml")


if __name__ == "__main__":
    from pages_access import install
    from hamburg_reports import report_pages
    from delivery_pages import generate
    from pages_rss import daily_pages, observations, publish
    root = Path(sys.argv[1])
    sites = observations(root)
    install(root, BASE, TAG, daily_pages(sites) | generate(root) | report_pages(root))
    publish(root, sites)
    prepare(root)
