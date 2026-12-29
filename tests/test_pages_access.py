import tempfile
import unittest
from pathlib import Path
from scripts import pages_access, pages_seo


class AccessTest(unittest.TestCase):
    def test_routes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "index.html").write_text('<head></head><nav class=site-nav id=site-nav><a href=/toulouse/>Toulouse</a></nav><footer class="site-footer"></footer>')
            (root / "sitemap.xml").write_text(f'<urlset xmlns="{pages_seo.NS}"/>')
            pages_access.install(root, pages_seo.BASE, pages_seo.TAG)
            urls = dict(pages_seo.locations(root / "sitemap.xml"))
            portal = (root / "index.html").read_text()
            self.assertIn('Toulouse <small>LFBO</small>', portal)
            self.assertIn('.site-nav .airport-links', portal)
            self.assertNotIn('reports-v1.css', portal)
            customers = ("lessors", "banks", "airlines", "suppliers")
            for slug in ("pricing", "contact", *customers):
                if slug in customers:
                    legacy = root / slug / "index.html"
                    self.assertTrue(pages_seo.Head(legacy).noindex)
                    self.assertNotIn(pages_seo.BASE + slug + "/", urls)
                    slug = "customers/" + slug
                    self.assertIn(f'content="0;url=/{slug}/"', legacy.read_text())
                    self.assertNotIn(f'href="/{legacy.parent.name}/"', portal)
                page = (root / slug / "index.html").read_text()
                self.assertIn('aria-controls="access-menu"', page)
                if slug.startswith("customers/"):
                    self.assertIn("Illustrative scenario", page)
                    self.assertEqual(page.count('type="range"'), 2)
                    self.assertIn('href="/contact/"', page)
                url = pages_seo.BASE + slug + "/"
                self.assertIn(url, urls)
                self.assertEqual(pages_seo.Head(root / slug / "index.html").canonicals, [url])
                self.assertIn(f'/{slug}/', (root / "index.html").read_text())

    def test_team_contact_links(self):
        title, intro, cards = pages_access.PAGES["contact"]
        self.assertIn("Airframe Flow team", title)
        self.assertNotIn("Alexandre Girard", title + intro + cards)
        self.assertNotIn("girard-davila.net", cards)
        for topic in ("sales", "research", "corrections", "press", "contact"):
            address = f"{topic}@airframe-flow.com"
            self.assertIn(f'href="mailto:{address}">{address}</a>', cards)

    def test_nav_uses_published_airports_in_order(self):
        portal = ('<nav class=site-nav id=site-nav><a href=/#sample>Free sample</a>'
                  '<a href=/mirabel/>Mirabel</a><a href="/mobile/">Mobile</a></nav>')
        nav = pages_access.navigation(portal)
        self.assertIn("CYMX", nav)
        self.assertNotIn("LFBO", nav)
        self.assertLess(nav.index("KBFM"), nav.index("Pricing"))
        self.assertLess(nav.index("Contact"), nav.index("#sample"))
        self.assertEqual(nav.count("#sample"), 1)
