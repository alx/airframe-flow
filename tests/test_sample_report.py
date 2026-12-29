"""Offline smoke tests for the final public sample."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


@unittest.skipUnless(all(importlib.util.find_spec(m) for m in ("reportlab", "lxml", "pypdf")),
                     "PDF dependencies installed in Pages")
class Sample(unittest.TestCase):
    def setUp(self):
        from scripts import sample_report as report
        self.report = report
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = self.root = Path(temp.name)
        day = "2026-12-27"
        (root / "newsletter.json").write_text(json.dumps({"date": day, "forecast": 64}))
        (root / "index.html").write_text("""<nav><a href=/#sample>Free sample</a></nav><section id=sample><form action="https://formspree.io/f/x"></form></section>
<section id=outlook><p>Experimental 29 Dec 2026 to 27 Jan 2027 UTC</p></section>
<h3>Reported activity · 2026-11-28 to 2026-12-27</h3>
<div aria-label="Reported assembly site activity"><table><tbody>
<tr><th>Toulouse · Airbus</th><td>37</td><td>47</td></tr>
<tr><th>Mobile · Airbus</th><td>16</td><td>11</td></tr>
<tr><th>Mirabel · Airbus</th><td>8</td><td>9</td></tr>
</tbody></table></div><a data-brevo="topics">Updates</a>""")
        (root / "privacy").mkdir()
        (root / "privacy/index.html").write_text("<p>If you request a free sample Formspree</p>")
        for site in report.SITES:
            folder = root / site.lower() / "data"
            folder.mkdir(parents=True)
            (folder / "industrial.json").write_text(json.dumps({"as_of": day, "daily": [
                {"date": day, "coverage": "full", "active": 20, "aged": 6, "disrupted": site == "Mobile"}]}))
            (folder / "economic-brief.json").write_text(json.dumps({"windows": [
                {"days": 7, "end": day, "usable": 14, "required": 14,
                 "metrics": [{"key": "test_flight_candidates", "current": 12}]}]}))

    def test_build(self):
        self.report.build(self.root)
        html = (self.root / "index.html").read_text()
        self.assertIn(f'<a class="sample-primary" href="{self.report.FORM}">Get a free sample report</a>', html)
        self.assertNotIn("#sample", html)
        self.assertNotIn("<section id=sample", html)
        self.assertNotIn("<iframe", html)
        self.assertNotIn("formspree.io", html)
        self.assertIn('data-brevo="topics"', html)
        self.assertNotIn("Formspree", (self.root / "privacy/index.html").read_text())
        path = self.root / "sample/report.pdf"
        text = self.report.PdfReader(str(path)).pages[0].extract_text()
        self.assertIn("61 first flights and 67 deliveries", text)
        self.assertIn("64 estimated deliveries", text)
        self.assertIn("Mobile\n12\nn/a\nn/a", text)
        with self.assertRaises(ValueError):
            self.report.validate(path, self.report.date(2099, 12, 31))

    def test_inconsistent_data(self):
        (self.root / "newsletter.json").write_text('{"date":"2026-12-28","forecast":null}')
        with self.assertRaisesRegex(ValueError, "Inconsistent"):
            self.report.build(self.root)
