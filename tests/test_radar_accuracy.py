import json
import sqlite3
import unittest
from datetime import date

from radar.accuracy import audit
from radar.engine import scorecard


class Audit(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("create table snapshots(day text primary key, body text)")
        self.uid = "Airbus|A350|123"
        self.row = dict(
            first="2026-01-01",
            airport="LFBO",
            maker="Airbus",
            programme="A350",
            msn="123",
            first_source="feed",
            hex="abc123",
            coverage_start="2025-01-01",
            through="2026-01-09",
            probabilities={"7": 0.8, "30": 0.5},
        )
        self.label = dict(
            id=self.uid,
            airport="LFBO",
            first="2026-01-01",
            hex="ABC123",
            source="independent record 1",
            known_on="2026-02-10",
            through="2026-02-09",
        )
        self.day = date(2026, 2, 10)
        self.freeze("2026-01-10", {self.uid: self.row})

    def freeze(self, day, aircraft):
        doc = dict(issued=day, model="test", aircraft=aircraft)
        self.db.execute("insert into snapshots values (?,?)", (day, json.dumps(doc)))

    def test_first_supported_per_aircraft_and_inclusive_horizon(self):
        self.freeze("2026-01-11", {self.uid: dict(self.row, probabilities={"7": 0.1})})
        for day, expected in [("2026-01-17", 0.04), ("2026-01-18", 0.64)]:
            result = audit(self.db, [dict(self.label, delivered=day)], self.day)
            self.assertEqual(result["identity"]["precision"], 1)
            week, fortnight, month, _ = result["delivery"]
            self.assertEqual(week["n"], 1)
            self.assertEqual(week["brier"], expected)
            self.assertEqual(month["brier"], 0.25)
            self.assertIsNone(fortnight["brier"])
            self.assertNotIn(self.uid, json.dumps(result))

    def test_review_coverage_and_conflicts(self):
        self.freeze(
            "2026-01-11", {"Airbus|A350|456": dict(self.row, msn="456", hex=None)}
        )
        for change in (
            dict(hex="000123"),
            dict(airport="EDHI"),
            dict(first="2026-01-02"),
        ):
            result = audit(self.db, [dict(self.label, **change)], self.day)
            self.assertEqual(result["identity"]["match_rate"], 0.5)
            self.assertEqual(result["identity"]["precision"], 0)
            self.assertEqual(
                result["delivery"][0]["excluded"], {"identity_conflict": 1}
            )
        empty = audit(self.db, [], self.day)
        self.assertIsNone(empty["identity"]["precision"])
        self.assertIsNone(empty["delivery"][0]["brier"])

    def test_no_negative_from_silence(self):
        for change, reason in [
            (dict(through="2026-01-16"), "incomplete"),
            (dict(delivered="2026-01-09"), "already_delivered"),
        ]:
            week = audit(self.db, [dict(self.label, **change)], self.day)["delivery"][0]
            self.assertEqual(week["excluded"], {reason: 1})
        pending = audit(self.db, [], date(2026, 1, 17))["delivery"][0]
        self.assertEqual(pending["excluded"], {"pending": 1})
        week = audit(self.db, [self.label], self.day)["delivery"][0]
        self.assertEqual(week["delivered_rate"], 0)

    def test_reject_bad_evidence(self):
        for rows in (
            [self.label] * 2,
            [dict(self.label, source=" ")],
            [dict(self.label, source="feed")],
            [dict(self.label, known_on="2026-03-01")],
            [dict(self.label, delivered="2026-02-10")],
        ):
            with self.assertRaises(ValueError):
                audit(self.db, rows, self.day)

    def test_feed_score_cannot_settle_on_changed_identity_or_prior_delivery(self):
        for change in (
            dict(msn="456"),
            dict(first="2026-01-02"),
            dict(delivered="2026-01-09"),
        ):
            row = dict(self.row, through="2026-02-09", **change)
            current = dict(issued=str(self.day), aircraft={self.uid: row})
            self.assertEqual(scorecard(self.db, current)[0]["n"], 0)
