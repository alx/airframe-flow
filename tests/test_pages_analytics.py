import tempfile
import unittest
from pathlib import Path

from scripts import pages_analytics as ga


class AnalyticsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.page = self.root / "index.html"
        self.old = ('<script async src="https://www.googletagmanager.com/gtag/js?id='
                    + ga.SHARED + '"></script>\n<script>window.dataLayer = [];'
                    + f"gtag('config', '{ga.SHARED}');</script>")

    def test_replace_shared_tag(self):
        for tag in [self.old, self.old.replace(" = ", "=").replace("\n", ""), ""]:
            self.page.write_text(f"<head>{tag}</head><body>Map</body>")
            ga.prepare(self.root)
            html = self.page.read_text()
            self.assertNotIn(ga.SHARED, html)
            self.assertNotIn("googletagmanager", html)
            self.assertEqual(html.count(ga.LOADER), 1)
            self.assertIn(ga.ASSET, html)
            self.assertEqual((self.root / ga.ASSET).read_bytes(), ga.SCRIPT)
            self.assertEqual((self.root / "analytics-v2.js").read_bytes(), ga.SCRIPT)

    def test_unrecognized_tag_blocks_upload(self):
        self.page.write_text(f"<script>{ga.SHARED}</script><body></body>")
        with self.assertRaises(ValueError):
            ga.prepare(self.root)

    def test_privacy_copy(self):
        updated = ga.notice("<p><strong>Analytics:</strong> old</p>"
                            "<li><strong>Analytics</strong> old</li>"
                            "<p>The site sets no cookie of its own.</p>")
        self.assertIn(ga.ID, updated)
        self.assertIn(ga.CONTAINER, updated)
        self.assertIn('id="analytics-choice"', updated)
        self.assertIn("consent", updated)
        self.assertIn("180 days", updated)
