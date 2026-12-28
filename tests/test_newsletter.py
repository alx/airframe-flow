"""Offline publication, hosted signup and campaign safeguards."""
from datetime import date
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from scripts import newsletter as mail
from scripts import pages_signup


class Newsletter(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.page = self.root / "index.html"
        self.page.write_text('<form>sample_only</form><section class="section section-cta" '
                             'aria-labelledby=cta-h><input id=cta-email></section>')
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.today = date(2026, 12, 28)
        self.data = {"date": "2026-12-27", "delayed": False, "forecast": 60,
                     "rows": {t: [["toulouse", "Data <test>"]] for t in mail.LISTS}}

    def test_form_only_replaces_subscriptions(self):
        pages_signup.prepare(self.root, "")
        self.assertIn("cta-email", self.page.read_text())
        with self.assertRaises(ValueError):
            pages_signup.prepare(self.root, "https://sibforms.com.example.org/serve/bad")
        pages_signup.prepare(self.root, "https://abc.sibforms.com/serve/example")
        self.assertIn("sample_only", self.page.read_text())
        self.assertNotIn("cta-email", self.page.read_text())

    def test_edition(self):
        for airport in mail.AIRPORTS:
            folder = self.root / airport / "data"
            folder.mkdir(parents=True)
            stamp = self.data["date"]
            files = {
                "briefing": {"window": {"to": stamp}, "newly_observed": 2},
                "industrial": {"as_of": stamp, "tier": "public", "daily": [
                    {"date": "2026-12-26", "coverage": "full", "aged": 1},
                    {"date": stamp, "coverage": "full", "aged": 2, "active": 3}]},
                "economic-brief": {"windows": [{"days": 7, "usable": 14, "required": 14,
                    "end": stamp, "metrics": [{"key": "test_flight_candidates",
                                                "current": 42, "prior": 34}]}]},
                "anomalies": {"anomalies": [{"date": stamp, "description": "Unusual activity"},
                                             {"date": "2026-12-26", "description": "Old"}]},
            }
            for name, body in files.items():
                (folder / (name + ".json")).write_text(json.dumps(body))
        data = mail.snapshot(self.root)
        for topic in mail.LISTS:
            self.assertEqual(len(data["rows"][topic]), 3)
        self.assertIn("42", mail.render(data, "briefing")[1])
        self.assertNotIn("Old", mail.render(data, "anomaly")[1])

    @patch("scripts.newsletter.api")
    def test_routing(self, api):
        for topic, number in (("briefing", 5), ("risk", 6), ("anomaly", 7)):
            api.reset_mock()
            api.side_effect = [{"count": 0}, {"id": 13}, {}]
            mail.deliver(self.data, topic, self.today, self.db)
            payload = api.call_args_list[1].args[1]
            self.assertEqual(payload["recipients"], {"listIds": [number]})
            self.assertIn("{{ unsubscribe }}", payload["htmlContent"])
            self.assertIn("&lt;test&gt;", payload["htmlContent"])
            api.assert_called_with("emailCampaigns/13/sendNow", {})
            mail.deliver(self.data, topic, self.today, self.db)
            self.assertEqual(api.call_count, 3)

    @patch("scripts.newsletter.api")
    def test_read_only(self, api):
        api.side_effect = [{"senders": [dict(mail.SENDER, active=True)]},
                           {"id": 5}, {"id": 6}, {"id": 7}]
        with patch.dict("os.environ", {"BREVO_KEY": "mock"}):
            mail.check()
        self.assertTrue(all(len(c.args) == 1 for c in api.call_args_list))

    @patch("scripts.newsletter.api")
    def test_fresh_runner_finds_draft_on_second_page(self, api):
        api.side_effect = [{"count": 2, "campaigns": [{"name": "other"}]},
                           {"count": 2, "campaigns": [{"name": "airframe-flow-risk-2026-12-27"}]}]
        mail.deliver(self.data, "risk", self.today, self.db)
        self.assertEqual(api.call_count, 2)

    @patch("scripts.newsletter.api")
    def test_empty_and_stale(self, api):
        self.data["rows"]["risk"] = []
        mail.deliver(self.data, "risk", self.today, self.db)
        with self.assertRaises(ValueError):
            mail.deliver(self.data, "briefing", date(2027, 1, 21), self.db)
        api.assert_not_called()
