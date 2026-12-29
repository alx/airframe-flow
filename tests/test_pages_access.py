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
            self.assertIn(pages_access.NAV_FILE, portal)
            self.assertTrue((root / pages_access.NAV_FILE).is_file())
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

    def test_shared_header(self):
        portal = '<header class=site-header><nav id=site-nav><a href=/mirabel/>Mirabel</a></nav></header>'
        menu = pages_access.navigation(portal)
        labels = pages_access.airport_labels(portal)
        old = '<header class="site-header">Toulouse Airbus</header>'
        local = '<header class=site-header><nav id=site-nav><a href=/mirabel/map/>Map</a></nav></header>'
        for parts, content in [((), portal), (("blog",), ""), (("mirabel",), local),
                               (("mirabel", "aircraft", "c02769"), old)]:
            source = f'<head><title>C-FOYA · Toulouse Airbus Flow Tracker</title></head><body>{content}<main>Data</main></body>'
            result = pages_access.apply_header(source, parts, menu, labels)
            self.assertEqual(result.count('id="af-header"'), 1)
            self.assertEqual(result.count('id="access-menu"'), 1)
            self.assertIn("Mirabel <small>CYMX</small>", result)
            self.assertIn("<main>Data</main>", result)
            if content == old:
                self.assertNotIn("Toulouse Airbus", result)
                self.assertIn("<title>C-FOYA · Mirabel | Airframe Flow</title>", result)
                self.assertIn('href="/mirabel/aircraft/"', result)
                self.assertIn('aria-current="true" href="/mirabel/"', result)
            if content == local:
                self.assertIn('/mirabel/map/', result)
