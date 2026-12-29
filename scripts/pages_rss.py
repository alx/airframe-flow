"""RSS 2.0 from reviewed posts and the staged site's daily airport observations."""
from datetime import date, datetime, time, timezone
from email.utils import format_datetime
from html import escape
import json
from pathlib import Path
from xml.etree import ElementTree as ET

BASE = "https://airframe-flow.com/"
AIRPORTS = {"toulouse": "Toulouse", "mirabel": "Mirabel", "mobile": "Mobile"}
FEEDS = {"all": "All updates", "blog": "Industry blog",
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


def activity(root, site, name):
    data = json.loads((root / site / "data/industrial.json").read_text())
    cutoff = date.fromisoformat(data["as_of"])
    for row in data["daily"]:
        day = date.fromisoformat(row["date"])
        if day > cutoff:
            continue
        if row.get("coverage") == "full" and not row.get("disrupted"):
            title = f"{name} · {day} · {row['active']} active aircraft"
            summary = (f"Observed pipeline at {name} on {day}. Active aircraft: {row['active']}. "
                       f"Aged inventory: {row['aged']}. These are inferred signals, "
                       "not confirmed deliveries.")
        else:
            title = f"{name} · {day} · Limited coverage"
            summary = "Incomplete or disrupted observations. No reliable daily comparison."
        if data["tier"] == "public":
            summary += " Public data is delayed."
        yield day, title, summary, f"{site}/pipeline/", f"{site}-{day}"


def publish(root):
    feeds = {"blog": [(date.fromisoformat(p["date"]), p["title"], p["summary"],
                       f"blog/{p['slug']}/", "blog-" + p["slug"])
                      for p in json.loads(POSTS.read_text(encoding="utf-8"))]}
    for key, name in AIRPORTS.items():
        feeds[key] = list(activity(root, key, name))
    feeds["all"] = [item for entries in feeds.values() for item in entries]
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
        for day, title, summary, path, uid in sorted(feeds[key], reverse=True)[:60]:
            if uid in seen or not (root / path / "index.html").is_file():
                raise ValueError(f"Duplicate RSS entry or missing destination: {uid} ({path})")
            seen.add(uid)
            item = ET.SubElement(channel, "item")
            ET.SubElement(item, "title").text = title
            ET.SubElement(item, "link").text = BASE + path
            ET.SubElement(item, "guid", isPermaLink="false").text = BASE + "feeds/id/" + uid
            stamp = datetime.combine(day, time.min, timezone.utc)
            ET.SubElement(item, "pubDate").text = format_datetime(stamp, usegmt=True)
            ET.SubElement(item, "description").text = escape(summary)
        ET.indent(rss)
        target = folder / f"{key}.xml"
        ET.ElementTree(rss).write(target, encoding="utf-8", xml_declaration=True)
        ET.parse(target)
        print(f"Published {target} with {len(seen)} items")
