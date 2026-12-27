"""Exercise the publication boundary and the production Hugo partial."""
from datetime import date
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from scripts.processing import prediction_view as pv

TODAY = date(2026, 12, 27)


def fixture():
    active = {}
    records = {}
    for i in range(12):
        uid = f"private-{i}"
        row = dict(id=uid, maker="Airbus", airport="LFBO" if i < 10 else "CYMX",
                   first="2026-10-01", programme="A350", probabilities={"7": .55, "14": 0})
        active[uid] = row
        for day in ("01", "11", "12"):
            record = dict(row, issued=f"2026-12-{day}", days=7, p=.6, y=i % 2)
            records[uid + day] = record
    active["other"] = dict(row, maker="Boeing")
    active["handed-over"] = dict(row, delivered="2026-12-15")
    return (dict(issued=str(TODAY), aircraft=active),
            dict(coverage="2026-12-26", records=records))


class PredictionTest(unittest.TestCase):
    def test_scopes_and_maturity(self):
        feed, state = fixture()
        portal = pv.view(feed, state, TODAY)
        self.assertEqual(portal["active"], 12)
        self.assertNotIn("private-", json.dumps(portal))
        local = pv.view(feed, state, TODAY, "LFBO")
        self.assertEqual(local["active"], 10)
        week, fortnight, month, two = local["rows"]
        self.assertEqual(week["expected"], 6)
        self.assertEqual(week["n"], 20)
        self.assertEqual(week["aircraft"], 10)
        self.assertEqual(week["reported"], 50)
        self.assertEqual(week["predicted"], 60)
        self.assertEqual(week["skill"], -4)
        self.assertEqual(fortnight["expected"], 0)
        self.assertNotIn("expected", month)
        self.assertNotIn("predicted", two)
        small = pv.view(feed, state, TODAY, "CYMX")["rows"][0]
        self.assertNotIn("expected", small)
        self.assertNotIn("reported", small)
        self.assertFalse(pv.view(feed, state, TODAY, "KBFM"))

    def test_late_publication_and_stale_feed(self):
        feed, state = fixture()
        feed["issued"] = "2026-12-21"
        state["records"]["private-111"]["delivered_pub"] = "2026-12-30"
        data = pv.view(feed, state, TODAY, "LFBO")
        self.assertFalse(data["issued"])
        self.assertEqual(data["rows"][0]["n"], 19)
        self.assertNotIn("predicted", data["rows"][0])

    def test_subscriber_from_real_engine(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(pv.siteconfig, "ROOT", Path(tmp)):
            export = Path(tmp) / "feed.json"
            export.write_text(json.dumps(dict(issued=str(TODAY), aircraft=[
                dict(id=f"private-{i}", maker="Airbus", programme="A350", airport="LFBO",
                     coverage_start="2026-01-01", through="2026-12-26", vintage="2026-12-27",
                     first="2026-12-20" if i < 10 else "2026-01-01", hex="abcdef")
                for i in range(22)])))
            with patch.dict(pv.os.environ, {"RADAR_EXPORT": str(export),
                                           "RADAR_VALIDATION_DIR": tmp}):
                feed, state, _ = pv.build("subscriber")
            panel = pv.view(feed, state, TODAY, "LFBO")
            self.assertEqual(panel["rows"][0]["supported"], 10)
            self.assertEqual(panel["rows"][0]["expected"], 0)
            self.assertNotIn("abcdef", json.dumps(panel))

    def test_public_removes_preceding_subscriber_data(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(pv.siteconfig, "ROOT", Path(tmp)):
            files = [Path(tmp) / "data/sites" / sid / "hugo-data/prediction.json"
                     for sid in ["portal", *pv.siteconfig.site_ids()]]
            for file in files:
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text("private")
            with patch.object(pv, "read", side_effect=AssertionError):
                pv.main("public")
            self.assertFalse(any(f.exists() for f in files))

    @unittest.skipUnless(shutil.which("hugo"), "requires Hugo")
    def test_hugo(self):
        site = Path(__file__).resolve().parents[1] / "site"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for path in ["layouts/partials/prediction.html", "assets/css/prediction.css",
                         "assets/css/site.css", "assets/css/landing.css", "assets/css/briefing.css"]:
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(site / path, root / path)
            (root / "hugo.toml").write_text('[params]\nicao = "LFBO"\n')
            (root / "layouts/index.html").write_text("""
                <!doctype html>
                {{ range slice "css/site.css" "css/landing.css" "css/briefing.css" }}
                  {{ $css := resources.Get . | minify }}
                  <link rel="stylesheet" href="{{ $css.RelPermalink }}">
                {{ end }}
                <div class="wrap portal" id="landing">{{ partial "prediction.html" . }}</div>
            """)
            (root / "data").mkdir()
            data = pv.view(*fixture(), TODAY, "LFBO")
            data["observation"] = pv.observation({"sites": {"LFBO": {
                "days": 28, "window_days": 31, "last": "2026-12-24"}}}, "LFBO", TODAY)
            (root / "data/prediction.json").write_text(json.dumps(data))
            subprocess.run(["hugo", "--minify"], cwd=root, check=True)
            page = (root / "public/index.html").read_text()
            for word in ("LFBO", "Within 30 days", "Insufficient history", "28 of 31", "50%", "-4%"):
                self.assertIn(word, page)
            self.assertNotIn("private-", page)

            chrome = shutil.which("google-chrome") or shutil.which("chromium")
            if chrome:
                self.check_widths(root, chrome, page)

    def check_widths(self, root, chrome, page):
        public = root / "public"
        (public / "panel.html").write_text(page.replace('href=/css/', 'href=css/')
                                          .replace('href="/css/', 'href="css/'))
        wrapper = public / "check.html"
        wrapper.write_text("""
          <!doctype html><body><script>
          for (const width of [320, 390, 768, 1024]) {
            const frame = document.createElement('iframe');
            frame.width = width;
            frame.height = 3000;
            frame.onload = () => {
              const doc = frame.contentDocument;
              doc.querySelector('details').open = true;
              const grids = [...doc.querySelectorAll('.prediction-grid')];
              const fits = [doc.documentElement, ...grids, ...doc.querySelectorAll('.prediction-grid > div')]
                .every(el => el.scrollWidth <= el.clientWidth);
              const cols = new Set([...grids[0].children].map(el => el.offsetLeft));
              if (fits && grids.length === 2 && cols.size === (width < 901 ? 2 : 4))
                frame.id = 'ok-' + width;
            };
            frame.src = 'panel.html';
            document.body.append(frame);
          }
          </script>
        """)
        result = subprocess.run(
            [chrome, "--headless", "--disable-gpu", "--allow-file-access-from-files",
             f"--user-data-dir={root / 'profile'}", "--dump-dom", wrapper.as_uri()],
            check=True, capture_output=True, text=True, timeout=30)
        for width in [320, 390, 768, 1024]:
            self.assertIn(f'id="ok-{width}"', result.stdout)
