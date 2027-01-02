"""Exercise the shared production header with all three host stylesheets."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from scripts import pages_access as access

SITE = Path(__file__).resolve().parents[1] / "site"
CHROME = shutil.which("google-chrome")
PORTAL = ('<header class=site-header><nav id=site-nav><a href=/toulouse/>Toulouse</a>'
          '<a href=/mirabel/>Mirabel</a><a href=/mobile/>Mobile</a><a href=/hamburg/>Hamburg</a><a href=/renton/>Renton</a><a href=/everett/>Everett</a></nav></header>')
CHECK = """<!doctype html><body><script>
for (const name of ['home','blog','plane']) {
  for (const width of [320,390,768,1000,1001,1100,1210,1211,1310,1311,1363]) {
    const frame = document.createElement('iframe');
    frame.width = width;
    frame.height = 760;
    frame.onload = () => {
      const doc = frame.contentDocument;
      const menu = doc.querySelector('#access-menu');
      const toggle = doc.querySelector('.access-toggle');
      if (width <= 1000) {
        if (menu.offsetWidth) return;
        toggle.click();
      } else if (doc.querySelector('header').offsetHeight > 75) return;
      if (!menu.offsetWidth || doc.body.scrollWidth > width ||
          doc.querySelector('.sample-primary').getBoundingClientRect().right > width) return;
      doc.querySelector('.teams summary').click();
      if (!doc.querySelector('.teams a').offsetWidth) return;
      doc.querySelector('.feeds summary').click();
      const feeds = doc.querySelectorAll('.feeds a');
      if (doc.querySelector('.teams').open || feeds.length !== 6 ||
          !feeds[0].offsetWidth || feeds[0].getBoundingClientRect().right > width ||
          feeds[0].getBoundingClientRect().left < 0) return;
      frame.id = name + '-' + width;
    };
    frame.src = name + '.html';
    document.body.append(frame);
  }
}
</script>"""


@unittest.skipUnless(CHROME, "requires Google Chrome")
class NavigationTest(unittest.TestCase):
    def test_header_fits(self):
        styles = {"home": (SITE / "assets/css/site.css").read_text()
                  + (SITE / "assets/css/landing.css").read_text(),
                  "plane": (SITE / "static/css/detail.css").read_text(),
                  "blog": access.STYLE}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            menu = access.navigation(PORTAL).replace(
                access.SAMPLE, '<a class="sample-primary" href="#">Get a free sample report</a>')
            for name, css in styles.items():
                (root / f"{name}.html").write_text(
                    f'<!doctype html><style>{css}{access.NAV_CSS.decode()}</style>'
                    + '<body class="is-home">' + access.header(menu, ""))
            page = root / "check.html"
            page.write_text(CHECK)
            result = subprocess.run(
                [CHROME, "--headless", "--disable-gpu", "--allow-file-access-from-files",
                 f"--user-data-dir={root / 'profile'}", "--dump-dom", page.as_uri()],
                check=True, capture_output=True, text=True, timeout=40)
            for name in styles:
                for width in (320, 390, 768, 1000, 1001, 1100, 1210, 1211, 1363):
                    self.assertIn(f'id="{name}-{width}"', result.stdout)
