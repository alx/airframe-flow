"""Exercise the actual Hugo scorecard and styles in headless Chrome, offline."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

SITE = Path(__file__).resolve().parents[1] / "site"
CHROME = shutil.which("google-chrome") or shutil.which("chromium")

REPORT = {
    "pace": [
        {"maker": "Embraer", "source": "https://www.reuters.com/article", "through": "2026-09-30",
         "target": [80, 85], "expected": [59.8, 63.6], "actual": 52,
         "gap": [-11.6, -7.8], "remaining": [28, 33]},
        {"maker": "Boeing", "through": "2026-11-30", "actual": 569},
    ],
    "activity": [{"site": "toulouse", "maker": "Airbus", "first": 51, "delivered": 34,
                  "start": "2026-11-13", "end": "2026-12-12"}],
    "issues": [{"start": "2026-12-27", "end": "2027-01-25", "rows": [
        {"maker": "Embraer", "site": "worldwide", "expected": 5.7, "actual": None}]}],
}

# Use frames because desktop Chrome can enforce a minimum outer window width.
CHECK = """
<!doctype html><body><script>
for (const width of [320, 390, 430, 768, 1024]) {
  const frame = document.createElement('iframe');
  frame.width = width;
  frame.height = 3000;
  frame.onload = () => {
    const doc = frame.contentDocument;
    doc.querySelectorAll('details').forEach(el => el.open = true);
    const regions = doc.querySelectorAll('.table-scroll');
    const labels = doc.querySelectorAll('.mobile-label');
    const fits = [doc.documentElement, ...regions].every(el => el.scrollWidth <= el.clientWidth);
    const visible = [...labels].every(el => !!el.offsetWidth === (width < 861));
    if (doc.body.innerText.includes("[reuters.com]") && regions.length === 3 && labels.length === 15 && fits && visible &&
        doc.body.innerText.includes('Pending') && doc.body.innerText.includes('-11.6 to -7.8'))
      frame.id = 'pass-' + width;
  };
  frame.src = 'index.html';
  document.body.append(frame);
}
</script>
"""


@unittest.skipUnless(CHROME and shutil.which("hugo"), "requires Chrome and Hugo")
class MobileScorecardTest(unittest.TestCase):
    def test_delivery_tables_fit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "layouts/partials").mkdir(parents=True)
            (root / "data").mkdir()
            (root / "hugo.toml").write_text('baseURL = "https://example.org/"')
            (root / "data/portal.json").write_text(json.dumps({"scorecard": REPORT}))
            shutil.copy(SITE / "layouts/partials/scorecard.html", root / "layouts/partials")
            shutil.copy(SITE / "layouts/partials/source-link.html", root / "layouts/partials")
            shutil.copytree(SITE / "assets/css", root / "assets/css")
            (root / "layouts/index.html").write_text("""
                <!doctype html>
                {{ range slice "css/site.css" "css/landing.css" "css/source-links.css" }}
                  {{ $css := resources.Get . | minify }}
                  <link rel="stylesheet" href="{{ strings.TrimPrefix "/" $css.RelPermalink }}">
                {{ end }}
                <div class="wrap portal" id="landing">{{ partial "scorecard.html" . }}</div>
            """)
            subprocess.run(["hugo"], cwd=root, check=True, capture_output=True)
            page = root / "public/check.html"
            page.write_text(CHECK)
            result = subprocess.run(
                [CHROME, "--headless", "--disable-gpu", "--allow-file-access-from-files",
                 f"--user-data-dir={root / 'profile'}", "--dump-dom", page.as_uri()],
                check=True, capture_output=True, text=True, timeout=30)
            for width in (320, 390, 430, 768, 1024):
                self.assertIn(f'id="pass-{width}"', result.stdout)
