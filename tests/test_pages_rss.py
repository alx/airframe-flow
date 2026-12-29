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
            pages_access.install(root, rss.BASE, pages_seo.TAG)
            rss.publish(root)
            for path in ["index.html", "blog/index.html", "mirabel/pipeline/index.html"]:
                html = (root / path).read_text()
                self.assertEqual(html.count('rel="alternate" type="application/rss+xml"'), 5)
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
                if key in rss.AIRPORTS:
                    self.assertEqual(len(items), 2)
                    self.assertIn("Limited coverage", items[0].findtext("title"))
                    self.assertIn("Aged inventory: 1", items[1].findtext("description"))
                    self.assertIn("delayed", items[1].findtext("description"))
                elif key == "blog":
                    self.assertTrue(all("/blog/" in i.findtext("link") for i in items))
