import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts import pages_layout


class SourceLinks(unittest.TestCase):
    def test_prebuilt_pages_get_assets_only_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            page = root / "index.html"
            page.write_text('<head></head><body><a href="https://www.reuters.com/">production</a></body>')
            for _ in range(2):
                pages_layout.install(root)
            for marker in ('data-source-styles', 'data-source-script'):
                self.assertEqual(page.read_text().count(marker), 1)
            self.assertEqual(len(list(root.glob("source-links-*"))), 2)

    @unittest.skipUnless(shutil.which("hugo"), "Hugo required")
    def test_hugo_link_hook(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree("site/layouts", root / "layouts")
            (root / "layouts/index.html").write_text("{{ .Content }}")
            (root / "hugo.toml").write_text('baseURL = "https://airframe-flow.com/"')
            (root / "content").mkdir()
            (root / "content/_index.md").write_text(
                '[production](https://www.reuters.com/story "Article") '
                '[pricing](/pricing/) [here](https://airframe-flow.com/) '
                '[email](mailto:hello@example.org) [section](#one)')
            subprocess.run(['hugo', '--source', tmp], check=True, capture_output=True)
            result = (root / "public/index.html").read_text()
            self.assertEqual(result.count("source-domain"), 1)
            self.assertIn('production <span class="source-domain">[reuters.com]</span>', result)
            self.assertIn('title="Article"', result)
