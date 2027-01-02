"""Offline publication, hosted signup and campaign safeguards."""
from datetime import date, datetime, timezone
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
        notice = self.root / "toulouse/privacy/index.html"
        notice.parent.mkdir(parents=True)
        notice.write_text("<p>If you subscribe to the briefing:</strong></p>"
                          "<li>Briefing subscription</strong></li>"
                          "The email address is sent to Formspree. Analytics data")
        for section in ("briefing", "pipeline", "activity"):
            directory = self.root / "toulouse" / section
            directory.mkdir()
            (directory / "index.html").write_text(section)
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.today = date(2026, 12, 28)
        self.data = {"date": "2026-12-27", "delayed": False, "forecast": 60,
                     "rows": {t: [["toulouse", "Data <test>"]] for t in mail.LISTS}}

    def test_public_routes(self):
        pages_signup.prepare(self.root, "")
        notice = (self.root / "privacy/index.html").read_text()
        self.assertIn("Brevo processes", notice)
        self.assertEqual(notice, (self.root / "toulouse/privacy/index.html").read_text())
        for slug, section in (("briefing", "briefing"), ("delivery-risk", "pipeline"),
                              ("production-anomalies", "activity")):
            html = (self.root / slug / "index.html").read_text()
            self.assertIn(f'0;url=/toulouse/{section}/"', html)
            self.assertIn(f'href="/toulouse/{section}/"', html)
            self.assertIn(f'https://airframe-flow.com/toulouse/{section}/', html)

    def test_missing_redirect_target(self):
        (self.root / "toulouse/activity/index.html").unlink()
        with self.assertRaisesRegex(ValueError, "production-anomalies"):
            pages_signup.install_routes(self.root)

    def test_form_only_replaces_subscriptions(self):
        pages_signup.prepare(self.root, "")
        html = self.page.read_text()
        self.assertEqual(html.count('data-brevo='), 1)
        src = pages_signup.TOPICS_FORM.replace("/serve/", "/v2/serve/")
        self.assertIn(f'data-brevo="topics" src="{src}"', html)
        self.assertEqual(html.count("<iframe "), 1)
        self.assertIn('loading="lazy"', html)
        self.assertNotIn('href="https://', html)
        self.assertIn("sample_only", html)
        self.assertIn('id="cta-h"', html)
        for link in (pages_signup.RISK_FORM, pages_signup.ANOMALY_FORM, pages_signup.WEEKLY_FORM):
            self.assertNotIn(link, html)
            with self.assertRaises(ValueError):
                pages_signup.prepare(self.root, link)

    def test_multi_list_override(self):
        with self.assertRaises(ValueError):
            pages_signup.prepare(self.root, "https://sibforms.com.example.org/serve/bad")
        with self.assertRaises(ValueError):
            pages_signup.prepare(self.root, "https://abc.sibforms.com/serve/../other")
        pages_signup.prepare(self.root, "https://abc.sibforms.com/v2/serve/example")
        self.assertIn('src="https://abc.sibforms.com/v2/serve/example"', self.page.read_text())
        self.assertIn("sample_only", self.page.read_text())
        self.assertNotIn("cta-email", self.page.read_text())
        self.assertIn('data-brevo="topics"', self.page.read_text())
        self.assertNotIn(pages_signup.TOPICS_FORM, self.page.read_text())

    @patch("scripts.newsletter.check")
    @patch("scripts.newsletter.build_opener")
    def test_weekly_signup_blocks_alerts(self, opener, check):
        response = opener.return_value.open.return_value.__enter__.return_value
        response.read.return_value = json.dumps(dict(self.data, signup=True, alerts_signup=False))
        with patch("sys.argv", ["newsletter", "--send", "alerts"]), \
                patch.dict("os.environ", {"BREVO_LIVE": "yes", "BREVO_ALERTS_LIVE": "yes"}), \
                patch("scripts.newsletter.Path", return_value=self.root):
            with patch.dict("os.environ", {"BREVO_ALERTS_LIVE": ""}):
                with self.assertRaisesRegex(SystemExit, "Alerts disabled"):
                    mail.main()
            with self.assertRaisesRegex(SystemExit, "multi-list"):
                mail.main()
        check.assert_not_called()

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
        pages_signup.prepare(self.root, "")
        data = mail.snapshot(self.root)
        self.assertTrue(data["signup"] and data["alerts_signup"])
        html = self.page.read_text()
        self.page.write_text(html.replace('data-brevo="topics"', 'data-brevo="briefing"'))
        self.assertFalse(mail.snapshot(self.root)["alerts_signup"])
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

    def edition(self, previous, first="101", delivered="N12", day="2026-12-26", **kwargs):
        path = self.root / mail.revisions.SOURCE
        path.parent.mkdir(parents=True, exist_ok=True)
        flight = dict(site="mobile", date="2026-12-10", test_registration="N99",
                      registration="N12", msn=first)
        delivery = dict(site="mobile", date=day, registration=delivered, msn="101")
        path.write_text(json.dumps(dict(coverage={"to": "2026-12-31"}, first_flights=[flight],
                                        deliveries=[delivery] if delivered else [])))
        data = dict(self.data, **kwargs)
        mail.revisions.update(self.root, data, previous, datetime(2026, 12, 28, int("revision_state" in previous), tzinfo=timezone.utc))
        return json.loads(json.dumps(data))

    @patch("scripts.newsletter.api")
    def test_revision_campaigns(self, api):
        initial = self.edition(self.data)
        self.assertEqual(initial["revisions"], [])
        revised = self.edition(initial, first="102", delivered="<N{{bad}}>")
        self.assertEqual(len(revised["revisions"]), 2)
        again = self.edition(revised, first="102", delivered="<N{{bad}}>")
        self.assertEqual(again, revised)
        for batch in revised["revisions"]:
            topic = batch["topic"]
            api.reset_mock()
            api.side_effect = [{"count": 0}, {"id": 13}, {}]
            mail.deliver(revised, topic, self.today, self.db, batch)
            mail.deliver(again, topic, self.today, self.db, batch)
            self.assertEqual(api.call_count, 3)
            payload = api.call_args_list[1].args[1]
            self.assertEqual(payload["recipients"]["listIds"], [6 if topic == "risk" else 7])
            html = payload["htmlContent"]
            self.assertIn("{{ unsubscribe }}", html)
            self.assertIn("MSN 101", html)
            self.assertIn("MSN 102" if topic == "anomaly" else "&lt;N&#123;", html)
            self.assertNotIn("{{bad}}", html)
            with self.assertRaises(ValueError):
                mail.deliver(revised, "briefing", self.today, self.db, batch)

    @patch("scripts.newsletter.api")
    def test_late_reports_cutoff_and_age(self, api):
        initial = self.edition(self.data, day="2026-12-28")
        self.assertNotIn("risk/101", initial["revision_state"]["known"])
        self.assertFalse(self.edition(initial, day="2026-12-28", date="2026-12-28")["revisions"])
        revised = self.edition(initial)
        batch, = revised["revisions"]
        self.assertIsNone(batch["rows"][0]["before"])
        mail.deliver(revised, "risk", date(2026, 12, 30), self.db, batch)
        api.assert_not_called()
        with self.assertRaisesRegex(ValueError, "publication tier"):
            self.edition(revised, delayed=True)
        with self.assertRaises(ValueError):
            self.edition(revised, date="2026-12-26")
        missing = self.edition(revised, delivered=None)
        self.assertEqual(self.edition(missing)["revisions"], [batch])
