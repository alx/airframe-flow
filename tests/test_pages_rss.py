from datetime import date, timedelta
from email.utils import parsedate_to_datetime
import json
from pathlib import Path
import tempfile
import unittest
from xml.etree import ElementTree as ET

from scripts import pages_access, pages_rss as rss, pages_seo


class FeedTest(unittest.TestCase):
    def test_published_feeds(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "index.html").write_text('<head></head><body><nav id=site-nav></nav></body>')
            (root / "sitemap.xml").write_text(f'<urlset xmlns="{pages_seo.NS}"/>')
            for site in rss.AIRPORTS:
                (root / site / "pipeline").mkdir(parents=True)
                (root / site / "pipeline/index.html").write_text("<head></head><body></body>")
                (root / site / "data").mkdir()
                data = {"tier": "public", "as_of": "2026-12-10", "daily": [
                    {"date": "2026-12-09", "coverage": "full", "active": 3, "aged": 1},
                    {"date": "2026-12-10", "coverage": "full", "disrupted": True},
                    {"date": "2026-12-11", "coverage": "full", "active": 999, "aged": 888}]}
                (root / site / "data/industrial.json").write_text(json.dumps(data))
            pages_access.install(root, rss.BASE, pages_seo.TAG, rss.daily_pages(rss.observations(root)))
            rss.publish(root)
            for path in ["index.html", "blog/index.html", "mirabel/pipeline/index.html"]:
                html = (root / path).read_text()
                self.assertEqual(html.count('rel="alternate" type="application/rss+xml"'), 6)
                for key in rss.FEEDS:
                    self.assertIn(f'href="/feeds/{key}.xml"', html)
            for key in rss.FEEDS:
                feed = ET.parse(root / f"feeds/{key}.xml")
                self.assertEqual(feed.getroot().get("version"), "2.0")
                items = feed.findall("channel/item")
                self.assertTrue(items)
                self.assertEqual(len(items), len({i.findtext("guid") for i in items}))
                dates = [parsedate_to_datetime(i.findtext("pubDate")) for i in items]
                self.assertEqual(dates, sorted(dates, reverse=True))
                for item in items:
                    self.assertTrue(item.findall("category"))
                    post = "\n\n".join(item.findtext(k) for k in ("title", "description", "link"))
                    tags = ", ".join("#" + c.text.replace(" ", "") for c in item.findall("category"))
                    self.assertLess(len(post + "\n\n" + tags), 500)
                if key == "daily":
                    self.assertEqual(len(items), 1)
                    self.assertEqual(items[0].findtext("link"), rss.BASE + "daily/2026-12-10/")
                    self.assertIn("Coverage gaps", items[0].findtext("description"))
                    self.assertFalse((root / "daily/2026-12-11").exists())
                if key in rss.AIRPORTS:
                    self.assertEqual(len(items), 2)
                    self.assertIn("Limited coverage", items[0].findtext("title"))
                    self.assertIn("1 first appeared", items[1].findtext("description"))
                    self.assertIn("delayed", items[1].findtext("description"))
                elif key == "blog":
                    self.assertTrue(all("/blog/" in i.findtext("link") for i in items))

    def test_digest_compares_only_complete_days(self):
        day = date(2026, 12, 10)
        prior = day - timedelta(days=7)
        sites = {key: {day: dict(coverage="full", tests=n),
                       prior: dict(coverage="full", tests=2)}
                 for n, key in enumerate(rss.AIRPORTS)}
        summary = rss.digest(sites, day)[2]
        self.assertIn("3 possible local test flights", summary)
        self.assertIn("Toulouse 0, Mirabel 1, Mobile 2", summary)
        self.assertIn("week earlier", summary)
        sites["mobile"][prior]["disrupted"] = True
        self.assertNotIn("week earlier", rss.digest(sites, day)[2])
        sites["mobile"][day]["coverage"] = "missing"
        partial = rss.digest(sites, day)[2]
        self.assertIn("1 possible local test flight in", partial)
        self.assertIn("excludes Mobile", partial)
        self.assertNotIn("week earlier", partial)
