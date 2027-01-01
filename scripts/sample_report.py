"""Publish the Brevo one-off sample using only the staged Pages edition."""
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sys

from lxml import html
from pypdf import PdfReader
from reportlab.lib.colors import HexColor
from reportlab.pdfgen.canvas import Canvas

FORM = "https://5e92efa2.sibforms.com/serve/MUIFAAP0WBxe6b7p81OfNCn-sybb1-mL1hOEg2VKEpGnZ9JqLOIrA1VNo_I-1-7bEOF8N0DGKklI4ETrbLPR_9xGcmfZlo4RUKbU3ljqpdn3qg2eEQqvBGNQM3hvIQIS2-KqX8koKkwdL6l70o_iIzrPrhOhW8TYPRakmMhH4yIeOeD_scoUhESz26cg70uUbxjJShOgzt4CftT6eg=="
SITES = ("Toulouse", "Mobile", "Mirabel")
BASE = "https://airframe-flow.com/"
NAVY, BLUE, TEAL, MUTED = "#12233F", "#2049AC", "#037968", "#445873"


def install(root):
    page = root / "index.html"
    source = page.read_text()
    source, n = re.subn(r"""<section\b[^>]*\sid=["']?sample(?=["'\s>])[^>]*>.*?</section>""",
                        "", source, flags=re.S)
    if n != 1 or "formspree.io" in source.lower():
        raise ValueError("Check sample markup on the portal")
    nav = re.compile(r"""<a\b[^>]*\bhref=["']?[^\s"'<>]*#sample["']?[^>]*>\s*Free sample\s*</a>""", re.I)
    button = f'<a class="sample-primary" href="{FORM}">Get a free sample report</a>'
    source, links = nav.subn(button, source)
    if not links:
        raise ValueError("Missing Free sample navigation link")
    page.write_text(source)
    for other in root.rglob("*.html"):
        if other != page:
            body = other.read_text()
            if "#sample" in body:
                other.write_text(nav.sub(button, body))
    for notice in root.glob("**/privacy/index.html"):
        body = re.sub(r"If you request a free sample.*?</p>",
                      "If you request a free sample</strong>, Brevo processes your work email "
                      "and any company or job title you provide to fulfil your one-time request. "
                      "This does not subscribe you to updates. Contact us above to request deletion.</p>",
                      notice.read_text(), flags=re.S)
        body = body.replace("Formspree handles separate sample requests.",
                            "Brevo also handles one-time sample requests separately.")
        if "formspree" in body.lower():
            raise ValueError(f"Check sample privacy disclosure in {notice}")
        notice.write_text(body)
    return html.fromstring(source)


def figures(root, portal, day):
    region = portal.xpath('//*[@aria-label="Reported assembly site activity"]')[0]
    period = region.xpath('preceding::h3[1]')[0].text_content()
    start, end = [date.fromisoformat(x) for x in re.findall(r"\d{4}-\d\d-\d\d", period)]
    # Fleet news and ADS-B have separate publication lags and labelled windows.
    today = datetime.now(timezone.utc).date()
    if end < start or end > today or day > today:
        raise ValueError(f"Invalid reported activity period {start}..{end}, ADS-B {day}, UTC {today}")
    counts = {}
    for tr in region.xpath('.//tbody/tr'):
        name, first, deliveries = [c.text_content().strip() for c in tr.xpath('./th|./td')]
        if name.endswith("· Airbus"):
            counts[name.split("·")[0].strip()] = (int(first), int(deliveries))
    rows = []
    for site in SITES:
        folder = root / site.lower() / "data"
        industry = json.loads((folder / "industrial.json").read_text())
        windows = json.loads((folder / "economic-brief.json").read_text())["windows"]
        week = next(w for w in windows if w["days"] == 7)
        if week["end"] != day.isoformat() or industry["as_of"] != week["end"]:
            raise ValueError("Inconsistent sample dates")
        metric = next(m for m in week["metrics"] if m["key"] == "test_flight_candidates")
        tests = metric["current"] if week["usable"] >= week["required"] else None
        now = next((r for r in industry["daily"] if r["date"] == week["end"]), {})
        full = now.get("coverage") == "full" and not now.get("disrupted")
        rows.append((site, *counts.get(site, (None, None)), tests,
                     now["active"] if full else None, now["aged"] if full else None))
    if not any(r[1] is not None for r in rows):
        raise ValueError("No assembly site reports")
    return start, end, rows


def render(path, day, period, rows, outlook, forecast, *, edition=None):
    edition = edition or day
    c = Canvas(str(path), pagesize=(595, 842), invariant=1)
    c.setTitle("Airbus delivery report | " + edition.isoformat())
    c.setAuthor("Airframe Flow")

    def box(x, y, w, h, color):
        c.setFillColor(HexColor(color))
        c.rect(x, 842-y-h, w, h, fill=1, stroke=0)

    def label(x, y, value, size=10, color=NAVY, bold=False, right=False):
        c.setFillColor(HexColor(color))
        c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        s = "n/a" if value is None else str(value)
        (c.drawRightString if right else c.drawString)(x, 842-y, s)

    box(0, 0, 595, 125, NAVY)
    box(40, 25, 4, 13, "#54D7C2")
    label(52, 36, "AIRFRAME FLOW", 11, "#FFFFFF", True)
    label(555, 36, "SAMPLE   /   " + edition.strftime("%d %b %Y").upper(), 10, "#BBD0FF", True, True)
    label(40, 79, "Airbus delivery report", 29, "#FFFFFF", True)
    label(40, 103, "Commercial aircraft   /   Three assembly sites   /   Independent research", 11, "#DDE7FF")
    label(40, 159, "Reported first flights and deliveries", 17, NAVY, True)
    label(40, 180, period, 10, MUTED)
    for x, name, color in [(350, "First flights", BLUE), (452, "Deliveries", TEAL)]:
        box(x, 172, 9, 9, color)
        label(x+14, 180, name, 10, MUTED)
    peak = max([1] + [v for row in rows for v in row[1:3] if v is not None])
    for i, (site, first, delivered, *_) in enumerate(rows):
        y = 201 + 46*i
        label(40, y+17, site, 12, NAVY, True)
        for j, (v, color) in enumerate([(first, BLUE), (delivered, TEAL)]):
            width = (v or 0)*362/peak
            box(142, y+j*14, width, 10, color)
            label(149+width, y+j*14+9, v, 10, color, True)
    complete = all(r[1] is not None for r in rows)
    if complete:
        label(40, 352, f"Across the three sites, reports show {sum(r[1] for r in rows)} first flights "
              f"and {sum(r[2] for r in rows)} deliveries.", 11, NAVY, True)
    label(40, 371, "Deliveries can include aircraft first flown before this period. The difference cannot measure inventory.", 10, MUTED)
    box(40, 390, 515, 1, "#DCE2EB")
    label(40, 421, "Testing and active inventory", 17, NAVY, True)
    label(40, 443, f"Testing from {day-timedelta(days=6)} to {day} UTC   /   Inventory on {day}", 10, MUTED)
    box(40, 456, 515, 24, "#EAF0FC")
    for x, title in zip([52, 301, 426, 541], ["Site", "Test aircraft-days", "Active aircraft", "Over 30 days"]):
        label(x, 472, title, 10, BLUE, True, x != 52)
    for i, (site, _, _, tests, active, aged) in enumerate(rows):
        y = 499+i*25
        for x, val in zip([52, 301, 426, 541], [site, tests, active, aged]):
            label(x, y, val, 11, NAVY, x == 52, x != 52)
        box(40, y+7, 515, .6, "#DCE2EB")
    label(40, 577, "Each candidate test aircraft counts once per day. The last column counts active aircraft first seen", 10, MUTED)
    label(40, 591, "over 30 days ago. Age alone cannot confirm a delay. Missing or insufficient data appear as n/a.", 10, MUTED)
    box(40, 613, 515, 91, "#EDF6F4")
    label(53, 637, "WORLDWIDE   /   30-DAY OUTLOOK", 10, TEAL, True)
    label(53, 665, f"{forecast} estimated deliveries" if forecast is not None else "Estimate unavailable", 17, NAVY, True)
    label(541, 664, outlook, 10, MUTED, False, True)
    label(53, 688, "Year-to-date daily delivery rate × 30, rounded. Seasonal peaks can distort this estimate.", 10, NAVY)
    label(40, 736, "Sources and method", 12, NAVY, True)
    label(40, 755, "Phil’s Airline Fleet News supplies trade reports. Airframe Flow infers testing from adsb.lol observations.", 10, MUTED)
    label(40, 770, "The worldwide estimate covers all Airbus sites. It is independent of Airbus guidance.", 10, MUTED)
    for x, title, url in [(40, "Delivery monitor", BASE+"#monitor"), (197, "Methodology", BASE+"toulouse/methodology/"),
                          (334, "Trade reports", "https://philsairlinefleetnews.co.uk/"), (470, "airframe-flow.com", BASE)]:
        label(x, 805, title, 9, BLUE, True)
        c.linkURL(url, (x, 33, x+85, 49), relative=0)
    c.showPage()
    c.save()


def validate(path, day):
    pdf = PdfReader(str(path), strict=True)
    if len(pdf.pages) != 1:
        raise ValueError("Unexpected report length")
    text = pdf.pages[0].extract_text()
    links = {a.get_object()["/A"]["/URI"] for a in pdf.pages[0]["/Annots"]}
    if BASE + "#monitor" not in links or len(links) != 4:
        raise ValueError("Missing PDF source links")
    for term in (*SITES, day.isoformat(), "Airbus delivery report", "30-DAY OUTLOOK"):
        if term not in text:
            raise ValueError(f"Missing PDF content: {term}")


def build(root):
    feed = json.loads((root / "newsletter.json").read_text())
    day = date.fromisoformat(feed["date"])
    portal = install(root)
    start, end, rows = figures(root, portal, day)
    window = portal.xpath('//*[@id="outlook"]/p[1]')
    outlook = window[0].text_content().split("UTC")[0].replace("Experimental", "").strip() if window else ""
    path = root / "sample/report.pdf"
    path.parent.mkdir(exist_ok=True)
    render(path, day, f"{start} to {end}", rows, outlook, feed["forecast"],
           edition=max(day, end))
    validate(path, day)
    print(f"Verified {path} for {day}")


if __name__ == "__main__":
    build(Path(sys.argv[1]))
