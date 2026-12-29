"""Publish reviewed news entries from config/blog.json with stable permalinks."""
import json
import re
from datetime import date
from html import escape
from pathlib import Path
from urllib.parse import urlsplit


def paragraph(block):
    if isinstance(block, str):
        return f"<p>{escape(block)}</p>"
    html = f"<h2>{escape(block['heading'])}</h2><p>{escape(block['text'])}</p>"
    if block.get("rows"):
        html += ('<div style="overflow-x:auto"><table style="width:100%;text-align:left">'
                 '<caption>Aircraft-days</caption><thead><tr><th>Activity</th>'
                 '<th>This week</th><th>Prior week</th><th>4-week mean</th>'
                 '</tr></thead><tbody>')
        for name, current, previous, mean in block["rows"]:
            html += f'<tr><th scope="row">{escape(name)}</th>'
            html += "".join(f"<td>{escape(v)}</td>" for v in (current, previous, mean))
            html += "</tr>"
        html += "</tbody></table></div>"
    links = []
    for label, url in block.get("links", []):
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname:
            raise ValueError("Expected HTTPS evidence link")
        links.append(f'<a href="{escape(url)}">{escape(label)}</a>')
    if links:
        html += '<p class="byline">' + " · ".join(links) + "</p>"
    return html


def pages(path=Path(__file__).resolve().parents[1] / "config/blog.json"):
    posts = json.loads(path.read_text(encoding="utf-8"))
    cards = []
    result = {}
    for post in sorted(posts, key=lambda p: p["date"], reverse=True):
        slug = post["slug"]
        key = "blog/" + slug
        source = urlsplit(post["source"])
        if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", slug) or key in result:
            raise ValueError(f"Invalid or duplicate blog slug: {slug}")
        if source.scheme != "https" or not source.hostname:
            raise ValueError(f"Expected an HTTPS source for {slug}")
        published = date.fromisoformat(post["date"])
        stamp = f'<time datetime="{published}">{published:%d %b %Y}</time>'
        title = escape(post["title"])
        summary = escape(post["summary"])
        publisher = escape(post["publisher"])
        cards.append(f"""<section><p class="byline">{stamp} · {publisher}</p>
<h2><a href="/{key}/">{title}</a></h2><p>{summary}</p></section>""")
        paragraphs = "".join(paragraph(p) for p in post["paragraphs"])
        if "Weekly Briefing" in post.get("categories", []):
            byline = f"Airframe Flow · {publisher} · {stamp}"
            credit = "Explore the Toulouse industrial briefing"
        else:
            byline = f"Airframe Flow · Based on {publisher} reporting from {stamp}"
            credit = f"Read the original report at {publisher}"
        result[key] = (title, summary, f"""<section class="story">
<p class="byline">{byline}</p>
{paragraphs}
<p><a href="{escape(post['source'])}">{credit}</a></p>
<a href="/blog/">← All posts</a></section>""")
    result["blog"] = ("Industry blog",
                      "Aircraft production and delivery news, with analysis from Airframe Flow.",
                      "".join(cards))
    return result
