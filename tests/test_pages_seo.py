import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

from scripts import pages_seo as seo


class PagesSEOTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.robot = self.root / "robots.txt"
        self.robot.write_text("User-agent: *\nDisallow: /hidden/\nSitemap: old\n")
        for path, name in [("", "sitemap.xml"), ("toulouse/", "toulouse/sitemap.xml"),
                           ("toulouse/aircraft/abc/", "toulouse/aircraft-sitemap.xml")]:
            folder = self.root / path
            folder.mkdir(parents=True, exist_ok=True)
            url = seo.BASE + path
            (folder / "index.html").write_text(
                f'<head><title>Old</title><link rel=canonical href={url}>'
                '<meta name=description content="Old"></head><body>Monitor</body>')
            (self.root / name).write_text(
                f'<urlset xmlns="{seo.NS}"><url><loc>{url}</loc>'
                '<lastmod>2026-12-01</lastmod></url></urlset>')
        self.aircraft = self.root / "toulouse/aircraft-sitemap.xml"

    def test_complete_site(self):
        seo.prepare(self.root)
        items = dict(seo.locations(self.root / "sitemap.xml"))
        self.assertEqual(len(items), 3)
        entry = items[seo.BASE + "toulouse/aircraft/abc/"]
        self.assertEqual(entry.findtext(seo.TAG + "lastmod"), "2026-12-01")
        self.assertEqual(self.robot.read_text(),
                         f"User-agent: *\nDisallow: /hidden/\n\nSitemap: {seo.BASE}sitemap.xml\n")
        html = (self.root / "index.html").read_text()
        for value in (seo.TITLE, seo.DESCRIPTION, "application/ld+json", "<body>Monitor</body>"):
            self.assertIn(value, html)

    def test_llms_uses_published_links(self):
        data = self.root / "toulouse/data"
        data.mkdir()
        (data / "release.json").write_text("{}")
        seo.prepare(self.root)
        guide = (self.root / "llms.txt").read_text(encoding="utf-8")
        self.assertTrue(guide.startswith("# Airframe Flow\n\n> "))
        self.assertIn(f"({seo.BASE}sitemap.xml)", guide)
        self.assertIn(f"({seo.BASE}toulouse/data/release.json)", guide)
        self.assertNotIn("aircraft.json", guide)
        self.assertNotIn("/customers/", guide)
        self.assertNotIn("/aircraft/abc/", guide)
        self.assertNotIn("llms.txt", (self.root / "sitemap.xml").read_text())

    def test_missing_sitemap(self):
        self.aircraft.unlink()
        with self.assertRaisesRegex(ValueError, "pages missing"):
            seo.prepare(self.root)

    def test_missing_target(self):
        (self.root / "toulouse/aircraft/abc/index.html").unlink()
        with self.assertRaisesRegex(ValueError, "missing canonical"):
            seo.prepare(self.root)

    def test_wrong_canonical(self):
        (self.root / "toulouse/index.html").write_text('<link rel=canonical href="/wrong/">')
        with self.assertRaisesRegex(ValueError, "expected canonical"):
            seo.prepare(self.root)

    def test_duplicate(self):
        self.aircraft.write_bytes((self.root / "sitemap.xml").read_bytes())
        with self.assertRaisesRegex(ValueError, "duplicate"):
            seo.prepare(self.root)

    def test_invalid_xml(self):
        self.aircraft.write_text("<urlset>")
        with self.assertRaises(ET.ParseError):
            seo.prepare(self.root)
