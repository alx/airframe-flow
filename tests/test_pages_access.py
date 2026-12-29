import tempfile
import unittest
from pathlib import Path
from scripts import pages_access, pages_seo


class AccessTest(unittest.TestCase):
    def test_routes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "index.html").write_text('<nav></nav><footer class="site-footer"></footer>')
            (root / "sitemap.xml").write_text(f'<urlset xmlns="{pages_seo.NS}"/>')
            pages_access.install(root, pages_seo.BASE, pages_seo.TAG)
            urls = dict(pages_seo.locations(root / "sitemap.xml"))
            for slug in ("pricing", "contact"):
                url = pages_seo.BASE + slug + "/"
                self.assertIn(url, urls)
                self.assertEqual(pages_seo.Head(root / slug / "index.html").canonicals, [url])
                self.assertIn(f'/{slug}/', (root / "index.html").read_text())

    def test_nav_uses_published_airports_in_order(self):
        portal = ('<nav class=site-nav id=site-nav><a href=/#sample>Free sample</a>'
                  '<a href=/mirabel/>Mirabel</a><a href="/mobile/">Mobile</a></nav>')
        nav = pages_access.navigation(portal)
        self.assertIn("CYMX", nav)
        self.assertNotIn("LFBO", nav)
        self.assertLess(nav.index("KBFM"), nav.index("Pricing"))
        self.assertLess(nav.index("Contact"), nav.index("#sample"))
        self.assertEqual(nav.count("#sample"), 1)
