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


def labels(hamburg=False):
    return {**FEEDS, "hamburg": "Hamburg activity"} if hamburg else FEEDS


def discovery(hamburg=False):
    return "".join(f'<link rel="alternate" type="application/rss+xml" '
                   f'title="Airframe Flow — {title}" href="{BASE}feeds/{key}.xml">'
                   for key, title in labels(hamburg).items())


def menu(hamburg=False):
    links = "".join(f'<a href="/feeds/{key}.xml" type="application/rss+xml">{title}</a>'
                    for key, title in labels(hamburg).items())
    return ('<details class="feeds"><summary>RSS</summary><div>'
            '<small>Copy a link into your feed reader</small>' + links + '</div></details>')


def labels_by_site(root):
    if (root / "hamburg/data/industrial.json").is_file():
        return {**AIRPORTS, "hamburg": "Hamburg"}
    return AIRPORTS


def observations(root):
    """Use only the staged edition, respecting each airport's publication cutoff."""
    sites = {}
    airports = labels_by_site(root)
    for site in airports:
        data = json.loads((root / site / "data/industrial.json").read_text())
        cutoff = date.fromisoformat(data["as_of"])
        sites[site] = {day: dict(row, delayed=data["tier"] == "public")
                       for row in data["daily"]
                       if (day := date.fromisoformat(row["date"])) <= cutoff}
    return sites


def usable(row):
    return row and row.get("coverage") == "full" and not row.get("disrupted")


def activity(site, rows):
    name = site.title()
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
    missing = [site.title() for site in sites if site not in current]
    if current:
        total = sum(current.values())
        breakdown = ", ".join(f"{k.title()} {v}" for k, v in current.items())
        noun = "flight" if total == 1 else "flights"
        summary = f"We identified {total} possible local test {noun} in ADS-B data ({breakdown})."
        if not missing and previous.keys() == current.keys():
            summary += f" We counted {sum(previous.values())} across the same sites a week earlier."
        if missing:
            summary += f" Limited coverage excludes {', '.join(missing)}."
        summary += " These counts measure flights, not deliveries."
    else:
        summary = ("Coverage gaps or disruptions prevent a reliable comparison. "
                   "Missing data does not mean flight testing stopped.")
    if any(rows.get(day, {}).get("delayed") for rows in sites.values()):
        summary += " Public data is delayed."
    return day, title, summary, f"daily/{day}/", f"daily-{day}", ("Airbus", "Aviation", "Flight Testing")


def daily_pages(sites):
    """Build linked daily editions from exactly the data available to the feed."""
    reports = {}
    days = sorted(set.intersection(*(set(rows) for rows in sites.values())))
    for i, day in enumerate(days):
        _, title, _, path, _, _ = digest(sites, day)
        links = []
        for j, label in ((i-1, "← Previous"), (i+1, "Next →")):
            if 0 <= j < len(days):
                links.append(f'<a href="/daily/{days[j]}/">{label}</a>')
        links.insert(1 if i else 0, '<a href="/feeds/daily.xml">Daily RSS</a>')
        cards = '<nav aria-label="Daily reports">' + ''.join(links) + '</nav>'
        for key in sites:
            name = key.title()
            row = sites[key][day]
            prior = sites[key].get(day - timedelta(days=7))
            current = row.get("tests") if usable(row) else None
            previous = prior.get("tests") if usable(prior) else None
            delta = "Comparison unavailable"
            if current is None:
                delta = "Limited coverage"
            elif previous is not None:
                compare_day = day - timedelta(days=7)
                change = f'{current - previous:+d}' if current != previous else 'Unchanged'
                delta = f'{change} vs {compare_day:%d %b}'
            cells = ''
            for field, label in (("active", "Open cases"), ("aged", "Over 30 days")):
                n = row.get(field) if usable(row) else None
                cells += f'<div><dt>{label}</dt><dd>{n if n is not None else "—"}</dd></div>'
            cards += (f'<section><h2>{name}</h2><strong>{current if current is not None else "—"}</strong>'
                      f'<span>Candidate flights</span><small>{delta}</small><dl>{cells}</dl>'
                      f'<a href="/{key}/pipeline/">Open pipeline →</a></section>')
        note = 'Public data is delayed. ' if any(r[day].get("delayed") for r in sites.values()) else ''
        cards += (f'<p>{note}Candidate flights are local round trips of at least five minutes. '
                  'One aircraft can fly several times. Open cases include aircraft that did not fly that day. '
                  'A dash means unavailable. ADS-B observations cannot confirm deliveries.</p>')
        counts = [rows[day].get("tests") if usable(rows[day]) else None for rows in sites.values()]
        if None not in counts:
            n = sum(counts)
            summary = f'{n} candidate test flight{"s" if n != 1 else ""} across {len(sites)} sites'
            before = [rows.get(day - timedelta(days=7)) for rows in sites.values()]
            if all(usable(row) and row.get('tests') is not None for row in before):
                summary += f' · {sum(row["tests"] for row in before)} a week earlier'
        else:
            summary = 'Incomplete coverage · See available observations by site'
        reports[path.rstrip("/")] = title + ' UTC', summary, cards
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
    for key, label in labels("hamburg" in sites).items():
        rss = ET.Element("rss", version="2.0")
        channel = ET.SubElement(rss, "channel")
        home = f"{key}/pipeline/" if key in sites else "blog/" if key == "blog" else ""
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
