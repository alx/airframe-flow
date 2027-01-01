import json
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts import pages_watch as watch


class WatchTests(unittest.TestCase):
    def test_limitations(self):
        day = date(2026, 12, 30)
        for row in [None, {"coverage": "partial", "tests": 0},
                    {"coverage": "full", "disrupted": True, "tests": 5},
                    {"coverage": "full", "tests": None}]:
            self.assertIsNone(watch.total({"a": {day: row}}, day))

    def test_staged_home(self):
        end = date(2026, 12, 30)
        source = ('<head></head><body><header class=hero></header><nav class=report-nav></nav>'
                  '<section id=monitor aria-labelledby=title>Table</section></body>')
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(source, watch.render(root, source))
            for airport in watch.AIRPORTS:
                path = root / airport / "data"
                path.mkdir(parents=True)
                rows = [{"date": str(end - timedelta(days=i)), "coverage": "full",
                         "tests": 1 if i < 7 else 2} for i in range(-1, 14)]
                (path / "industrial.json").write_text(json.dumps({
                    "as_of": str(end), "tier": "public", "daily": rows}))
            result = watch.render(root, source)
            self.assertIn("30 Dec 2026 UTC · Delayed", result)
            self.assertIn("3 fewer vs 23 Dec", result)
            self.assertIn("21 latest 7 days", result)
            self.assertIn("42 prior 7 days", result)
            self.assertNotIn("2026-12-31", result)
            self.assertIn("id=monitor", result)
            self.assertEqual(4, result.count('class="edition"'))
            self.assertEqual(result, watch.render(root, result))
