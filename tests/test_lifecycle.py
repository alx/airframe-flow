"""Lifecycle reconstruction and inferred first-flight / delivery candidates."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

import polars as pl

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "processing"))
import lifecycle  # noqa: E402
import lifecycle_backtest  # noqa: E402


def row(**kw):
    base = dict(site="LFBO", date="2026-06-01", icao="abc123", registration="F-WWAB",
                actype="A20N", callsign="AIB01AB", max_alt_ft=None, min_dist_km=1.0,
                was_on_ground=True, first_ts=0, last_ts=1, points=10,
                dep_airport=None, dep_in_region=None,
                arr_airport=None, arr_in_region=None)
    base.update(kw)
    return base


def frame(rows):
    cols = ["site", *lifecycle.COLS]
    return pl.DataFrame([{c: r.get(c) for c in cols} for r in rows])


class Signals(unittest.TestCase):
    def test_classify_and_msn_hint(self):
        self.assertEqual(lifecycle.classify("F-WWAB", "AIB01AB"), ("F-WW", "AIB"))
        self.assertEqual(lifecycle.classify("G-ZONB", "EZY123"), (None, None))
        # Beluga freighters are not test flights
        self.assertIsNone(lifecycle.classify("F-GXLO", "BGA113R")[1])
        self.assertEqual(lifecycle.msn_hint("13440R3A"), "13440")
        self.assertIsNone(lifecycle.msn_hint("AIB01AB"))


class Lifecycles(unittest.TestCase):
    def test_build_lifecycles(self):
        rows = [
            row(date="2026-06-01"),
            row(date="2026-06-03", max_alt_ft=12000, dep_airport="LFBO",
                dep_in_region=True, arr_airport="LFBO", arr_in_region=True),
            row(date="2026-06-03", icao="def456", registration="G-TEST", callsign="EZY1"),
        ]
        lives = lifecycle.build_lifecycles(frame(rows))
        life = lives["abc123"]
        self.assertEqual(life["first"], "2026-06-01")
        self.assertEqual(life["last"], "2026-06-03")
        self.assertEqual(life["days"], 2)
        self.assertEqual(life["registrations"], ["F-WWAB"])
        self.assertEqual(len(life["movements"]), 1)

    def test_first_flight_confidence_and_date(self):
        rows = [
            # high: test registration + test callsign; first airborne day is 06-03
            row(icao="a1", registration="F-WWAB", callsign="AIB01AB", date="2026-06-01"),
            row(icao="a1", registration="F-WWAB", callsign="AIB01AB", date="2026-06-03",
                max_alt_ft=12000, dep_airport="LFBO", dep_in_region=True,
                arr_airport="LFBO", arr_in_region=True),
            # medium: test callsign only
            row(icao="b2", registration="G-ABCD", callsign="AIB02CD", date="2026-06-02",
                max_alt_ft=9000, dep_airport="LFBO", dep_in_region=True,
                arr_airport="LFBO", arr_in_region=True),
            # no event: no test signal
            row(icao="c3", registration="G-ZZZZ", callsign="EZY123", date="2026-06-01",
                max_alt_ft=30000, dep_airport="LFBO", dep_in_region=True),
        ]
        lives = lifecycle.build_lifecycles(frame(rows))
        events = {e["icao"]: e for e in lifecycle.infer_first_flights(lives)}
        self.assertEqual(set(events), {"a1", "b2"})
        self.assertEqual(events["a1"]["date"], "2026-06-03")
        self.assertEqual(events["a1"]["confidence"], "high")
        self.assertEqual(events["b2"]["confidence"], "medium")
        self.assertEqual(events["a1"]["status"], "inferred")
        self.assertEqual(events["a1"]["provenance"]["source"], lifecycle.SOURCE)
        self.assertIn("test_registration:F-WW", events["a1"]["evidence"])

    def test_delivery_candidate_out_of_region(self):
        rows = [
            row(icao="a1", date="2026-06-01", max_alt_ft=12000, dep_airport="LFBO",
                dep_in_region=True, arr_airport="LFBO", arr_in_region=True),
            row(icao="a1", date="2026-06-10", max_alt_ft=30000, dep_airport="LFBO",
                dep_in_region=True, arr_airport="EGSS", arr_in_region=False),
        ]
        lives = lifecycle.build_lifecycles(frame(rows))
        first = lifecycle.infer_first_flights(lives)
        dels = lifecycle.infer_deliveries(lives, first)
        self.assertEqual(len(dels), 1)
        d = dels[0]
        self.assertEqual(d["kind"], "delivery_candidate")
        self.assertEqual(d["date"], "2026-06-10")
        self.assertEqual(d["arr_airport"], "EGSS")
        self.assertEqual(d["confidence"], "high")

    def test_delivery_candidate_registration_change(self):
        rows = [
            row(icao="a1", date="2026-06-01", registration="F-WWAB", callsign="AIB01AB",
                max_alt_ft=12000, dep_airport="LFBO", dep_in_region=True,
                arr_airport="LFBO", arr_in_region=True),
            row(icao="a1", date="2026-06-12", registration="G-NEW", callsign="EZY1"),
        ]
        lives = lifecycle.build_lifecycles(frame(rows))
        first = lifecycle.infer_first_flights(lives)
        dels = lifecycle.infer_deliveries(lives, first)
        self.assertEqual(len(dels), 1)
        self.assertEqual(dels[0]["confidence"], "medium")
        self.assertTrue(any("registration_change" in e for e in dels[0]["evidence"]))

    def test_reconcile_matches_by_site_date_registration(self):
        events = [
            dict(kind="first_flight", site="LFBO", date="2026-09-01",
                 registration="F-WWIG", msn_hint=None, confidence="high"),
            dict(kind="first_flight", site="LFBO", date="2026-02-01",
                 registration="F-OTHER", msn_hint=None, confidence="medium"),
        ]
        phils = dict(first_flights=[
            dict(site="toulouse", date="2026-09-02", msn="13493",
                 test_registration="F-WWIG", registration="G-ZONB"),
            dict(site="toulouse", date="2026-10-01", msn="99999",
                 test_registration="F-NOPE", registration="G-NOPE"),
        ], deliveries=[])
        rec = lifecycle.reconcile(events, phils)
        self.assertEqual(rec["first_flight"]["inferred"], 2)
        self.assertEqual(rec["first_flight"]["reference"], 2)
        self.assertEqual(rec["first_flight"]["matched"], 1)
        self.assertEqual(rec["first_flight"]["inferred_only"], 1)
        self.assertEqual(rec["first_flight"]["reference_only"], 1)

    def test_expanded_feed_and_backtest_are_publication_aware(self):
        events = [
            dict(kind="first_flight", icao="a1", site="LFBO", date="2026-09-01",
                 maker="Airbus", programme="A320 family", confidence="high"),
            dict(kind="first_flight", icao="b2", site="LFBO", date="2026-09-10",
                 maker="Airbus", programme="A320 family", confidence="medium"),
            dict(kind="delivery_candidate", icao="a1", date="2026-09-20"),
            dict(kind="first_flight", icao="c3", site="LFBO", date="2026-09-11",
                 maker=None, programme=None, confidence="low"),
        ]
        feed = lifecycle_backtest.expanded_feed(events, "2026-12-27")
        assert feed is not None
        self.assertEqual({r["id"] for r in feed["aircraft"]},
                         {"Airbus|A320 family|a1", "Airbus|A320 family|b2"})
        a1 = next(r for r in feed["aircraft"] if r["id"].endswith("|a1"))
        self.assertEqual(a1["delivered"], "2026-09-20")
        self.assertEqual(a1["hex"], "a1")
        self.assertEqual(a1["through"], "2026-09-11")   # latest inferred first flight

    def test_reconcile_reads_phils_json(self):
        with tempfile.TemporaryDirectory() as td:
            doc = Path(td) / "deliveries.json"
            doc.write_text(json.dumps(dict(first_flights=[], deliveries=[])))
            self.assertEqual(json.loads(doc.read_text())["first_flights"], [])


if __name__ == "__main__":
    unittest.main()
