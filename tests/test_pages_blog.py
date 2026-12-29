import json
import tempfile
import unittest
from pathlib import Path

from scripts import pages_access, pages_blog, pages_seo


class BlogTest(unittest.TestCase):
    def test_blog_routes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "index.html").write_text('<nav id="site-nav"></nav>')
            (root / "sitemap.xml").write_text(f'<urlset xmlns="{pages_seo.NS}"/>')
            pages_access.install(root, pages_seo.BASE, pages_seo.TAG)
            urls = dict(pages_seo.locations(root / "sitemap.xml"))
            self.assertIn('href="/blog/"', (root / "index.html").read_text())
            listing = (root / "blog/index.html").read_text()
            self.assertLess(listing.index("boeing-november-2026"),
                            listing.index("airbus-december-2026-delivery-target"))
            for slug in pages_blog.pages():
                page = root / slug / "index.html"
                url = pages_seo.BASE + slug + "/"
                self.assertIn(url, urls)
                self.assertEqual(pages_seo.Head(page).canonicals, [url])
                if slug != "blog":
                    self.assertIn(f'href="/{slug}/"', listing)
                    self.assertIn('href="/blog/"', page.read_text())

    def test_editorial_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "posts.json"
            post = dict(slug="test", date="2026-01-01", publisher="News",
                        source="https://example.org/", title="A & B",
                        summary="Summary", paragraphs=["<text>"])
            path.write_text(json.dumps([post]))
            title, _, story = pages_blog.pages(path)["blog/test"]
            self.assertEqual(title, "A &amp; B")
            self.assertIn("&lt;text&gt;", story)
            self.assertIn('href="https://example.org/"', story)
            for batch in ([post, post], [dict(post, slug="../bad")],
                          [dict(post, source="javascript:bad")]):
                path.write_text(json.dumps(batch))
                with self.assertRaises(ValueError):
                    pages_blog.pages(path)

    def test_briefing_evidence(self):
        block = dict(heading="A & B", text="<text>", rows=[["<name>", "4", "5", "6"]],
                     links=[["<source>", "https://example.org/"]])
        story = pages_blog.paragraph(block)
        self.assertIn("<h2>A &amp; B</h2>", story)
        self.assertIn("&lt;name&gt;", story)
        self.assertIn("&lt;source&gt;", story)
        with self.assertRaises(ValueError):
            pages_blog.paragraph(dict(block, links=[["bad", "javascript:bad"]]))
