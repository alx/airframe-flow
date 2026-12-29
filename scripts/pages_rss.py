"""RSS 2.0 from reviewed posts and the staged site's daily airport observations."""
from datetime import date, datetime, time, timezone, timedelta
from email.utils import format_datetime
from html import escape
import json
from pathlib import Path
from xml.etree import ElementTree as ET

BASE = "https://airframe-flow.com/"
AIRPORTS = {"toulouse": "Toulouse", "mirabel": "Mirabel", "mobile": "Mobile"}
FEEDS = {"all": "All updates", "daily": "Daily digest", "blog": "Industry blog",
         **{key: name + " activity" for key, name in AIRPORTS.items()}}
ATOM = "http://www.w3.org/2005/Atom"
POSTS = Path(__file__).resolve().parents[1] / "config/blog.json"


def discovery():
    return "".join(f'<link rel="alternate" type="application/rss+xml" '
                   f'title="Airframe Flow — {title}" href="{BASE}feeds/{key}.xml">'
                   for key, title in FEEDS.items())


def menu():
    links = "".join(f'<a href="/feeds/{key}.xml" type="application/rss+xml">{title}</a>'
                    for key, title in FEEDS.items())
    return ('<details class="feeds"><summary>RSS</summary><div>'
            '<small>Copy a link into your feed reader</small>' + links + '</div></details>')


def observations(root):
    """Use only the staged edition, respecting each airport's publication cutoff."""
    sites = {}
    for site in AIRPORTS:
        data = json.loads((root / site / "data/industrial.json").read_text())
        cutoff = date.fromisoformat(data["as_of"])
        sites[site] = {day: dict(row, delayed=data["tier"] == "public")
                       for row in data["daily"]
                       if (day := date.fromisoformat(row["date"])) <= cutoff}
    return sites


def usable(row):
    return row and row.get("coverage") == "full" and not row.get("disrupted")


def activity(site, rows):
    name = AIRPORTS[site]
    for day, row in rows.items():
        title = f"{name} · {day:%d %b %Y}"
        if usable(row):
            prior = rows.get(day - timedelta(days=7))
            change = ""
            if usable(prior):
                delta = row["active"] - prior["active"]
                change = (f", {abs(delta)} {'more' if delta > 0 else 'fewer'} than a week earlier"
                          if delta else ", unchanged from a week earlier")
            title += " · Airbus flight testing"
            summary = (f"Airframe Flow tracked {row['active']} aircraft in the {name} test pipeline"
                       f"{change}. Of those, {row['aged']} first appeared in local testing over "
                       "30 days ago. ADS-B observations cannot confirm deliveries.")
        else:
            title += " · Limited coverage"
            summary = (f"Disruption or gaps in ADS-B coverage at {name} make a daily comparison "
                       "unreliable. Missing observations do not imply that testing stopped.")
        if row["delayed"]:
            summary += " Public data is delayed."
        yield day, title, summary, f"{site}/pipeline/", f"{site}-{day}", ("Airbus", name, "Aviation")


def digest(sites, day):
    def counts(stamp):
        return {site: rows[stamp]["tests"] for site, rows in sites.items()
                if usable(rows.get(stamp)) and rows[stamp].get("tests") is not None}

    current = counts(day)
    previous = counts(day - timedelta(days=7))
    title = f"Airbus flight testing · {day:%d %b %Y}"
    missing = [name for site, name in AIRPORTS.items() if site not in current]
    if current:
        total = sum(current.values())
        breakdown = ", ".join(f"{AIRPORTS[k]} {v}" for k, v in current.items())
        noun = "flight" if total == 1 else "flights"
        summary = f"We identified {total} possible local test {noun} in ADS-B data ({breakdown})."
        if not missing and previous.keys() == current.keys():
            summary += f" We counted {sum(previous.values())} across the same three sites a week earlier."
        if missing:
            summary += f" Limited coverage excludes {', '.join(missing)}."
        summary += " These counts measure flights, not deliveries."
    else:
        summary = ("Coverage gaps or disruptions prevent a reliable comparison across Toulouse, "
                   "Mirabel and Mobile. Missing data does not mean flight testing stopped.")
    if any(rows.get(day, {}).get("delayed") for rows in sites.values()):
        summary += " Public data is delayed."
    return day, title, summary, f"daily/{day}/", f"daily-{day}", ("Airbus", "Aviation", "Flight Testing")


def daily_pages(sites):
    """Retain dated destinations for all days in the public series."""
    reports = {}
    details = {key: {item[0]: item[2] for item in activity(key, rows)}
               for key, rows in sites.items()}
    for day in set.intersection(*(set(rows) for rows in sites.values())):
        _, title, summary, path, _, _ = digest(sites, day)
        cards = "".join(f'<section><h2>{name}</h2><p>{escape(details[key][day])}</p>'
                        f'<a href="/{key}/pipeline/">Explore the {name} pipeline →</a></section>'
                        for key, name in AIRPORTS.items())
        cards += ("<p>We count candidate test flights that take off and land at the same "
                  "airport and last at least five minutes. One aircraft can fly several times. "
                  "The pipeline also includes aircraft that did not fly that day.</p>")
        reports[path.rstrip("/")] = title, summary, cards
    return reports


def publish(root, sites=None):
    sites = sites or observations(root)
    feeds = {"blog": [(date.fromisoformat(p["date"]), p["title"], p["summary"],
                       f"blog/{p['slug']}/", "blog-" + p["slug"],
                       tuple(p.get("categories", ["Aviation"])))
                      for p in json.loads(POSTS.read_text(encoding="utf-8"))]}
    for key, rows in sites.items():
        feeds[key] = list(activity(key, rows))
    feeds["all"] = [item for entries in feeds.values() for item in entries]
    # A new subscriber gets one digest, never a backlog of automated posts.
    latest = max(set.intersection(*(set(rows) for rows in sites.values())))
    feeds["daily"] = [digest(sites, latest)]
    ET.register_namespace("atom", ATOM)
    folder = root / "feeds"
    folder.mkdir(exist_ok=True)
    for key, label in FEEDS.items():
        rss = ET.Element("rss", version="2.0")
        channel = ET.SubElement(rss, "channel")
        home = f"{key}/pipeline/" if key in AIRPORTS else "blog/" if key == "blog" else ""
        ET.SubElement(channel, "title").text = "Airframe Flow — " + label
        ET.SubElement(channel, "link").text = BASE + home
        ET.SubElement(channel, "description").text = label + " from Airframe Flow."
        ET.SubElement(channel, "language").text = "en-GB"
        ET.SubElement(channel, f"{{{ATOM}}}link", rel="self", type="application/rss+xml",
                      href=f"{BASE}feeds/{key}.xml")
        seen = set()
        for day, title, summary, path, uid, tags in sorted(feeds[key], reverse=True)[:60]:
            if uid in seen or not (root / path / "index.html").is_file():
                raise ValueError(f"Duplicate RSS entry or missing destination: {uid} ({path})")
            seen.add(uid)
            item = ET.SubElement(channel, "item")
            ET.SubElement(item, "title").text = title
            ET.SubElement(item, "link").text = BASE + path
            ET.SubElement(item, "guid", isPermaLink="false").text = BASE + "feeds/id/" + uid
            for tag in tags:
                ET.SubElement(item, "category").text = tag
            stamp = datetime.combine(day, time.min, timezone.utc)
            ET.SubElement(item, "pubDate").text = format_datetime(stamp, usegmt=True)
            ET.SubElement(item, "description").text = escape(summary)
        ET.indent(rss)
        target = folder / f"{key}.xml"
        ET.ElementTree(rss).write(target, encoding="utf-8", xml_declaration=True)
        ET.parse(target)
        print(f"Published {target} with {len(seen)} items")
