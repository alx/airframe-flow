"""Exercise the same archive with and without a Pages custom domain."""
import io
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import build_pages


class PagesDomainTest(unittest.TestCase):
    def test_move_legacy_sample_once(self):
        for quote in (b'"', b"'", b""):
            monitor = b'<section id=' + quote + b'monitor' + quote + b'>Data</section>'
            sample = (b'<section class=section-cta id=' + quote + b'sample' + quote
                      + b' aria-labelledby=sample-heading>\n<form></form></section>')
            old = b'<div>' + monitor + b'</div>' + sample
            new = b'<div>' + sample + monitor + b'</div>'
            self.assertEqual(build_pages.place_sample(old), new)
            for unchanged in (new, monitor, sample):
                self.assertEqual(build_pages.place_sample(unchanged), unchanged)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dest = Path(tmp.name) / "pages"
        self.archive = Path(tmp.name) / "public.tar.gz"
        self.enterContext(patch.object(build_pages, "DEST", self.dest))
        self.files = {
            "index.html": (
                b'<a href=/airframe-flow/toulouse/map/?day=27#view>Map</a>'
                b'<link rel=canonical href="https://girard-davila.net/airframe-flow/">'
                b'<a href="https://github.com/alx/airframe-flow/issues">Issues</a>'
                b'<a href="https://other.example/airframe-flow/">External</a>'
                b'<a href="/airframe-flow-extra/">Other</a>'
            ),
            "toulouse/map/index.html": (
                b'<script>window.SITE_BASE="/airframe-flow/toulouse/";</script>'
                b'<script src=/airframe-flow/toulouse/site.js></script>'
            ),
            "toulouse/site.js": b'fetch("/airframe-flow/toulouse/data/example.json")',
            "toulouse/data/example.json": b'{"note":"/airframe-flow/"}',
            "archive.zip": b'\xff"/airframe-flow/"',
            "style.css": b'url(/airframe-flow/logo.svg)',
            "sitemap.xml": b'<loc>https://www.girard-davila.net/airframe-flow/mobile/</loc>',
            "robots.txt": b'Sitemap: https://alx.github.io/airframe-flow/sitemap.xml',
        }
        with tarfile.open(self.archive, "w:gz") as bundle:
            for name, data in self.files.items():
                info = tarfile.TarInfo("./" + name)
                info.size = len(data)
                bundle.addfile(info, io.BytesIO(data))

    def test_domain_and_rollback(self):
        original = self.archive.read_bytes()
        build_pages.main(self.archive, "airframe-flow.com")
        portal = (self.dest / "index.html").read_bytes()
        self.assertIn(b'href=/toulouse/map/?day=27#view', portal)
        self.assertIn(b'href="https://airframe-flow.com/"', portal)
        self.assertIn(b'https://github.com/alx/airframe-flow/issues', portal)
        self.assertIn(b'https://other.example/airframe-flow/', portal)
        self.assertIn(b'/airframe-flow-extra/', portal)
        for name, expected in {
            "toulouse/map/index.html": (
                b'<script>window.SITE_BASE="/toulouse/";</script>'
                b'<script src=/toulouse/site.js></script>'
            ),
            "toulouse/site.js": b'fetch("/toulouse/data/example.json")',
            "style.css": b'url(/logo.svg)',
            "sitemap.xml": b'<loc>https://airframe-flow.com/mobile/</loc>',
            "robots.txt": b'Sitemap: https://airframe-flow.com/sitemap.xml',
            "archive.zip": self.files["archive.zip"],
            "toulouse/data/example.json": self.files["toulouse/data/example.json"],
        }.items():
            self.assertEqual((self.dest / name).read_bytes(), expected, name)
        self.assertEqual(self.archive.read_bytes(), original)
        build_pages.main(self.archive)
        for name, data in self.files.items():
            self.assertEqual((self.dest / name).read_bytes(), data, name)

    def test_unexpected_domain(self):
        with self.assertRaises(ValueError):
            build_pages.main(self.archive, "other.example")
        self.assertFalse(self.dest.exists())
