"""Standalone publisher checks with no web or payment dependencies."""
import os
import sqlite3
import tempfile
import unittest
from datetime import timedelta
from unittest.mock import patch

from radar import engine
from radar.store import connect, today, init


def fixture(day):
    def ds(n):
        return str(day - timedelta(days=n))

    def record(uid, age, delay=None):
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
            self.data = engine.freeze(db, fixture(today()), today())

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
            settled = engine.freeze(db, after, today() + timedelta(days=17))
            self.assertEqual(settled["accuracy"][1]["brier"], 0.2066)
            self.assertEqual(settled["accuracy"][2]["n"], 0)
        doc = fixture(today())
        doc["aircraft"][-1]["hex"] = None
        self.assertFalse(engine.analyse(doc)["aircraft"]["privateABC"]["probabilities"])

    def test_anomaly(self):
        doc = fixture(today())
        day = lambda n: str(today() - timedelta(days=n))
        for r in doc["aircraft"][:12]:
            r.update(first=day(50), delivered=day(38))
        doc["aircraft"] = doc["aircraft"][:12] + doc["aircraft"][-1:]
        doc["aircraft"].extend(
            [dict(doc["aircraft"][-1], id=str(i), first=day(40)) for i in range(30, 33)]
        )
        self.assertEqual(len(engine.analyse(doc)["anomalies"][0]["affected"]), 3)
