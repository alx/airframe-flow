"""Standalone publisher checks with no web or payment dependencies."""
import os
import sqlite3
import tempfile
import unittest
from datetime import timedelta
from unittest.mock import patch

from radar import backtest, engine
from radar.store import connect, today, init


def fixture(day) -> dict:
    def ds(n):
        return str(day - timedelta(days=n))

    def record(uid, age, delay=None) -> dict:
        row = dict(
            id=uid,
            msn=uid,
            airport="LFBO",
            maker="Airbus",
            programme="A350",
            coverage_start=ds(150),
            through=ds(1),
            vintage=ds(0),
            first=ds(age),
            hex="abc123",
        )
        if delay is not None:
            row["delivered"] = ds(age - delay)
        return row

    return dict(
        issued=ds(0),
        aircraft=[record(str(i), 100, 12) for i in range(12)]
        + [record("pending" + str(i), 100) for i in range(10)]
        + [record("privateABC", 3)],
    )


class Archive(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.dict(os.environ, RADAR_DB=tmp.name + "/radar.db"))
        init()
        with connect() as db:
            self.data: dict = engine.freeze(db, fixture(today()), today())

    def test_issue(self):
        record = self.data["aircraft"]["privateABC"]
        self.assertEqual(record["probabilities"]["7"], 0)
        self.assertEqual(record["probabilities"]["14"], 0.5455)
        self.assertEqual(record["p50"], str(today() + timedelta(days=9)))
        with connect() as db:
            with self.assertRaises(ValueError):
                engine.freeze(db, fixture(today()), today())
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("delete from snapshots")
            after = fixture(today() + timedelta(days=17))
            after["aircraft"][-1].update(first=record["first"], delivered=record["p50"])
            settled: dict = engine.freeze(db, after, today() + timedelta(days=17))
            self.assertEqual(settled["accuracy"][1]["brier"], 0.2066)
            self.assertEqual(settled["accuracy"][2]["n"], 0)
        doc = fixture(today())
        doc["aircraft"][-1]["hex"] = None
        analysed: dict = engine.analyse(doc)
        self.assertFalse(analysed["aircraft"]["privateABC"]["probabilities"])

    def test_anomaly(self):
        doc = fixture(today())
        day = lambda n: str(today() - timedelta(days=n))
        for r in doc["aircraft"][:12]:
            r.update(first=day(50), delivered=day(38))
        doc["aircraft"] = doc["aircraft"][:12] + doc["aircraft"][-1:]
        doc["aircraft"].extend(
            [dict(doc["aircraft"][-1], id=str(i), first=day(40)) for i in range(30, 33)]
        )
        analysed: dict = engine.analyse(doc)
        self.assertEqual(len(analysed["anomalies"][0]["affected"]), 3)


class Backtest(unittest.TestCase):
    def doc(self) -> dict:
        return dict(issued="2026-12-26", aircraft=[
            dict(id="a", first="2026-11-01", delivered="2026-12-20", through="2026-12-26",
                 vintage="2026-12-26", airport="LFBO", maker="Airbus", programme="A350",
                 coverage_start="2026-09-01", hex="abc"),
            dict(id="b", first="2026-12-22", through="2026-12-26", vintage="2026-12-26",
                 airport="LFBO", maker="Airbus", programme="A350",
                 coverage_start="2026-09-01", hex="def"),
        ])

    def test_truncate_hides_future_events(self):
        t = backtest.truncate(self.doc(), "2026-12-10")
        assert t is not None
        rows = {r["id"]: r for r in t["aircraft"]}
        self.assertEqual(t["issued"], "2026-12-10")
        self.assertNotIn("b", rows)                 # first flight after the issue date
        self.assertNotIn("delivered", rows["a"])    # delivery after the issue date
        self.assertEqual(rows["a"]["through"], "2026-12-09")
        self.assertEqual(rows["a"]["vintage"], "2026-12-10")

    def test_evaluate_scores_only_observable_outcomes(self):
        snap = dict(aircraft={
            "a": dict(probabilities={"7": 0.4, "30": 0.9}),
            "c": dict(probabilities={"30": 0.5}),
        })
        rec = backtest.evaluate(snap, self.doc(), "2026-12-10")
        by = {(r["id"], r["days"]): r for r in rec}
        # a: 7d cutoff 12-17 is inside the feed coverage 12-26; delivered 12-20 -> 0
        self.assertEqual(by[("a", 7)]["y"], 0)
        # a: 30d cutoff 01-09 is past the feed coverage -> window incomplete -> skipped
        self.assertNotIn(("a", 30), by)
        # c: not in the feed and its 30d window is incomplete -> skipped
        self.assertNotIn(("c", 30), by)

    def test_walk_never_sees_future_rows(self):
        seen = []

        def run(doc):
            seen.append(doc)
            return dict(aircraft={r["id"]: dict(r, probabilities={"7": 0.5})
                                  for r in doc["aircraft"]})

        records, coverage = backtest.walk(self.doc(), ["2026-12-10"], run=run)
        self.assertEqual(len(seen), 1)
        ids = {r["id"] for r in seen[0]["aircraft"]}
        self.assertNotIn("b", ids)          # first flight after the issue date
        self.assertEqual(coverage[0]["active"], 1)
        self.assertEqual({(r["id"], r["days"]) for r in records}, {("a", 7)})

    def test_summary_metrics(self):
        rec = [dict(days=7, p=0.4, y=0), dict(days=7, p=0.4, y=1)]
        s = backtest.summary(rec, horizons=(7,))[0]
        self.assertEqual(s["n"], 2)
        self.assertEqual(s["reported_rate"], 0.5)
        self.assertEqual(s["brier"], 0.26)
