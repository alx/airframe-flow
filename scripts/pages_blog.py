"""Publish reviewed news entries from config/blog.json with stable permalinks."""
import json
import re
from datetime import date
from html import escape
from pathlib import Path
from urllib.parse import urlsplit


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
        paragraphs = "".join(f"<p>{escape(p)}</p>" for p in post["paragraphs"])
        result[key] = (title, summary, f"""<section class="story">
<p class="byline">Airframe Flow · Based on {publisher} reporting from {stamp}</p>
{paragraphs}
<p><a href="{escape(post['source'])}">Read the original report at {publisher}</a></p>
<a href="/blog/">← All posts</a></section>""")
    result["blog"] = ("Industry blog",
                      "Aircraft production and delivery news, with analysis from Airframe Flow.",
                      "".join(cards))
    return result
