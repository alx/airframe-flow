"""Temporal aircraft identities, inferred events, reconciliation and backtest."""

import json
import sys
import tempfile
import unittest
from datetime import date, timedelta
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


def day_range(start, end):
    d0, d1 = date.fromisoformat(start), date.fromisoformat(end)
    return [str(d0 + timedelta(days=i)) for i in range((d1 - d0).days + 1)]


def cov_doc(**sites):
    """Coverage document: site -> (start, end) or explicit date list."""
    out = {}
    for site, spec in sites.items():
        if isinstance(spec, tuple):
            out[site] = {"dates": day_range(*spec)}
        else:
            out[site] = {"dates": sorted(spec)}
    return {"sites": out}


class Signals(unittest.TestCase):
    def test_classify_and_msn_hint(self):
        self.assertEqual(lifecycle.classify("F-WWAB", "AIB01AB"), ("F-WW", "AIB"))
        self.assertEqual(lifecycle.classify("G-ZONB", "EZY123"), (None, None))
        self.assertIsNone(lifecycle.classify("F-GXLO", "BGA113R")[1])
        self.assertEqual(lifecycle.msn_hint("13440R3A"), "13440")
        self.assertEqual(lifecycle.msn_hint("4Y13493"), "13493")
        self.assertEqual(lifecycle.msn_hint("AIB442B"), "442")
        self.assertIsNone(lifecycle.msn_hint("AIB01IG"))   # sequence, not a serial


class TemporalIdentities(unittest.TestCase):
    def test_split_on_msn_hint_change(self):
        rows = [
            row(date="2026-03-11", icao="h1", registration="F-WWIG", callsign="13178"),
            row(date="2026-03-19", icao="h1", registration="F-WWIG", callsign="AIB01IG"),
            row(date="2026-08-03", icao="h1", registration="F-WWIG", callsign="4Y13493"),
            row(date="2026-08-20", icao="h1", registration="F-WWIG", callsign="13493S1"),
        ]
        ids = lifecycle.temporal_identities(frame(rows))
        self.assertEqual(len(ids), 2)
        self.assertEqual(ids[0]["msn_hint"], "13178")
        self.assertEqual(ids[0]["last"], "2026-03-19")
        self.assertEqual(ids[1]["msn_hint"], "13493")
        self.assertEqual(ids[1]["first"], "2026-08-03")
        self.assertEqual(ids[1]["id"], "h1#1")

    def test_registration_series_change_splits_identity(self):
        rows = [
            row(date="2026-06-01", icao="h3", registration="F-WWAB", callsign="AIB01AB"),
            row(date="2026-06-02", icao="h3", registration="F-WWAC", callsign="AIB01AC"),
        ]
        ids = lifecycle.temporal_identities(frame(rows))
        self.assertEqual(len(ids), 2)

    def test_test_to_customer_transition_stays_one_identity(self):
        rows = [
            row(date="2026-09-01", icao="h2", registration="F-WWIG", callsign="AIB01IG"),
            row(date="2026-09-11", icao="h2", registration="G-ZONB", callsign="EZY1"),
        ]
        ids = lifecycle.temporal_identities(frame(rows))
        self.assertEqual(len(ids), 1)
        self.assertEqual(ids[0]["registrations"],
                         [("2026-09-01", "F-WWIG"), ("2026-09-11", "G-ZONB")])
        self.assertEqual(lifecycle.registration_transition(ids[0]),
                         ("2026-09-11", "G-ZONB"))


class FirstFlights(unittest.TestCase):
    def test_requires_airborne_departure_from_compatible_geofence(self):
        rows = [
            row(icao="a1", date="2026-09-01", registration="F-WWAB", callsign="AIB01AB",
                actype="A20N", max_alt_ft=12000, dep_airport="LFBO", dep_in_region=True,
                arr_airport="LFBO", arr_in_region=True),
            # taxi only: no airborne departure -> no first flight
            row(icao="b2", date="2026-09-02", registration="F-WWAC", callsign="AIB01AC",
                actype="A20N", max_alt_ft=500, dep_airport="LFBO", dep_in_region=True,
                arr_airport="LFBO", arr_in_region=True),
            # A350 at Mobile (builds A220/A320 only) -> incompatible geofence
            row(icao="c3", site="KBFM", date="2026-09-03", registration="F-WWAD",
                callsign="AIB01AD", actype="A359", max_alt_ft=12000, dep_airport="KBFM",
                dep_in_region=True, arr_airport="KBFM", arr_in_region=True),
        ]
        ids = lifecycle.temporal_identities(frame(rows))
        events = lifecycle.infer_first_flights(ids)
        self.assertEqual({e["icao"] for e in events}, {"a1"})
        e = events[0]
        self.assertEqual(e["date"], "2026-09-01")
        self.assertEqual(e["confidence"], "high")
        self.assertEqual(e["status"], "inferred")
        self.assertIn("factory_geofence:LFBO:A320 family", e["evidence"])
        self.assertTrue(any("airborne_departure" in x for x in e["evidence"]))


class ObservationCoverage(unittest.TestCase):
    def test_per_site_coverage(self):
        rows = []
        for i in range(5):
            rows.append(row(icao=f"a{i}", date=f"2026-09-0{i+1}", site="LFBO",
                            dep_airport="LFBO", dep_in_region=True,
                            arr_airport="LFBO", arr_in_region=True))
        rows.append(row(icao="b1", date="2026-09-01", site="EDHI"))
        cov = lifecycle.observation_coverage(frame(rows))
        self.assertEqual(cov["LFBO"]["days"], 5)
        self.assertEqual(cov["LFBO"]["coverage"], 1.0)
        self.assertEqual(cov["LFBO"]["movement_days"], 5)
        self.assertEqual(cov["EDHI"]["days"], 1)
        self.assertEqual(cov["EDHI"]["coverage"], 0.2)
        self.assertEqual(cov["EDHI"]["movement_days"], 0)
        self.assertEqual(lifecycle.comparable_sites(cov), ["LFBO"])

    def test_coverage_for_window_restricts_dates(self):
        doc = {"sites": {"LFBO": {"dates": ["2026-01-01", "2026-09-01", "2026-12-26"]},
                         "EDHI": {"dates": ["2026-10-24", "2026-12-26"]}}}
        cov = lifecycle.coverage_for_window(doc, "2026-09-01", "2026-12-26")
        self.assertEqual(cov["LFBO"]["days"], 2)
        self.assertEqual(cov["LFBO"]["window_days"], 117)
        self.assertEqual(cov["EDHI"]["days"], 2)


class GeofenceAndEvidence(unittest.TestCase):
    def test_movement_carries_observation_site(self):
        rows = [row(icao="m1", date="2026-09-01", max_alt_ft=12000, dep_airport="LFBO",
                    dep_in_region=True, arr_airport="LFBO", arr_in_region=True)]
        ids = lifecycle.temporal_identities(frame(rows))
        self.assertEqual(ids[0]["movements"][0]["site"], "LFBO")

    def test_conflicting_departure_airport_is_rejected(self):
        # dep_airport conflicts with the observed site -> not factory origin
        rows = [row(icao="x1", date="2026-09-01", registration="F-WWAB",
                    callsign="AIB01AB", actype="A20N", max_alt_ft=12000,
                    dep_airport="EGSS", dep_in_region=False,
                    arr_airport="LFBO", arr_in_region=True)]
        ids = lifecycle.temporal_identities(frame(rows))
        self.assertEqual(lifecycle.infer_first_flights(ids), [])

    def test_conflicting_departure_is_not_delivery_evidence(self):
        rows = [
            row(icao="x2", date="2026-09-01", registration="F-WWAB", callsign="AIB01AB",
                actype="A20N", max_alt_ft=12000, dep_airport="LFBO", dep_in_region=True,
                arr_airport="LFBO", arr_in_region=True),
            row(icao="x2", date="2026-09-10", registration="F-WWAB", callsign="AIB01AB",
                actype="A20N", max_alt_ft=30000, dep_airport="EGSS", dep_in_region=False,
                arr_airport="KJFK", arr_in_region=False),
        ]
        ids = lifecycle.temporal_identities(frame(rows))
        first = lifecycle.infer_first_flights(ids)
        self.assertEqual(lifecycle.infer_deliveries(ids, first), [])

    def test_factory_origin_requires_observation_site_when_departure_missing(self):
        # departure airport missing and dep_in_region true, but the movement was
        # observed at another site than the attributed factory -> rejected
        rows = [
            row(icao="s1", date="2026-09-01", site="LFBO", registration="F-WWAB",
                callsign="AIB01AB", actype="A20N"),
            row(icao="s1", date="2026-09-10", site="KBFM", registration="F-WWAB",
                callsign="AIB01AB", actype="A20N", max_alt_ft=12000,
                dep_airport=None, dep_in_region=True),
        ]
        ids = lifecycle.temporal_identities(frame(rows))
        self.assertEqual(lifecycle.infer_first_flights(ids), [])

    def test_msn_hint_is_timestamped_and_not_used_before_observation(self):
        rows = [
            row(icao="h9", date="2026-09-01", registration="F-WWAB", callsign="AIB01AB",
                actype="A20N", max_alt_ft=12000, dep_airport="LFBO", dep_in_region=True,
                arr_airport="LFBO", arr_in_region=True),
            row(icao="h9", date="2026-09-20", registration="F-WWAB", callsign="13493S1",
                actype="A20N"),
        ]
        ids = lifecycle.temporal_identities(frame(rows))
        self.assertEqual(ids[0]["msn_hint"], "13493")
        self.assertEqual(ids[0]["msn_hint_date"], "2026-09-20")
        events = lifecycle.infer_first_flights(ids)
        self.assertEqual(len(events), 1)
        self.assertIsNone(events[0]["msn_hint"])   # not observed on the event date
        self.assertFalse(any("msn_hint" in x for x in events[0]["evidence"]))


class SingleFlightEvidence(unittest.TestCase):
    def test_single_flight_is_not_both_first_flight_and_delivery(self):
        # one flight: factory departure, airborne, out-of-region arrival
        rows = [row(icao="d9", date="2026-09-01", registration="F-WWAB",
                    callsign="AIB01AB", actype="A20N", max_alt_ft=12000,
                    dep_airport="LFBO", dep_in_region=True,
                    arr_airport="KJFK", arr_in_region=False)]
        ids = lifecycle.temporal_identities(frame(rows))
        first = lifecycle.infer_first_flights(ids)
        self.assertEqual(len(first), 1)
        self.assertEqual(lifecycle.infer_deliveries(ids, first), [])

    def test_same_flight_delivery_needs_independent_evidence(self):
        # a test->customer registration transition observed on/before the flight
        # is independent supporting evidence
        rows = [
            row(icao="d9", date="2026-08-20", registration="F-WWAB",
                callsign="AIB01AB", actype="A20N"),
            row(icao="d9", date="2026-09-01", registration="G-ZONB",
                callsign="EZY1", actype="A20N", max_alt_ft=12000,
                dep_airport="LFBO", dep_in_region=True,
                arr_airport="KJFK", arr_in_region=False),
        ]
        ids = lifecycle.temporal_identities(frame(rows))
        first = lifecycle.infer_first_flights(ids)
        self.assertEqual(len(first), 1)
        dels = lifecycle.infer_deliveries(ids, first)
        self.assertEqual(len(dels), 1)
        self.assertEqual(dels[0]["kind"], "delivery_candidate")
        self.assertEqual(dels[0]["date"], "2026-09-01")
        self.assertTrue(any(x.startswith("registration_transition:")
                            for x in dels[0]["evidence"]))


class Deliveries(unittest.TestCase):
    def test_factory_origin_departure_without_future_registration(self):
        rows = [
            row(icao="d1", date="2026-09-01", registration="F-WWAB", callsign="AIB01AB",
                actype="A20N", max_alt_ft=12000, dep_airport="LFBO", dep_in_region=True,
                arr_airport="LFBO", arr_in_region=True),
            row(icao="d1", date="2026-09-10", registration="F-WWAB", callsign="AIB01AB",
                actype="A20N", max_alt_ft=30000, dep_airport="LFBO", dep_in_region=True,
                arr_airport="EGSS", arr_in_region=False),
            row(icao="d1", date="2026-09-20", registration="G-NEW", callsign="EZY1",
                actype="A20N"),
        ]
        ids = lifecycle.temporal_identities(frame(rows))
        first = lifecycle.infer_first_flights(ids)
        dels = lifecycle.infer_deliveries(ids, first)
        self.assertEqual(len(dels), 1)
        d = dels[0]
        self.assertEqual(d["date"], "2026-09-10")
        self.assertEqual(d["registration"], "F-WWAB")   # at the event date, not G-NEW
        self.assertEqual(d["arr_airport"], "EGSS")
        self.assertEqual(d["confidence"], "high")
        self.assertIn("factory_origin_departure:LFBO", d["evidence"])

    def test_registration_transition_timestamped_at_first_observation(self):
        rows = [
            row(icao="e1", date="2026-09-01", registration="F-WWAB", callsign="AIB01AB",
                actype="A20N", max_alt_ft=12000, dep_airport="LFBO", dep_in_region=True,
                arr_airport="LFBO", arr_in_region=True),
            row(icao="e1", date="2026-09-15", registration="G-NEW", callsign="EZY1",
                actype="A20N"),
            row(icao="e1", date="2026-09-25", registration="G-NEW", callsign="EZY1",
                actype="A20N"),
        ]
        ids = lifecycle.temporal_identities(frame(rows))
        first = lifecycle.infer_first_flights(ids)
        dels = lifecycle.infer_deliveries(ids, first)
        self.assertEqual(len(dels), 1)
        self.assertEqual(dels[0]["kind"], "registration_transition")
        self.assertEqual(dels[0]["date"], "2026-09-15")   # first observation, not last
        self.assertEqual(dels[0]["registration"], "G-NEW")
        self.assertEqual(dels[0]["confidence"], "medium")


class Reconciliation(unittest.TestCase):
    def test_precision_and_recall_over_comparable_period(self):
        events = [
            dict(kind="first_flight", site="LFBO", date="2026-09-01", registration="F-WWIG",
                 msn_hint=None, confidence="high"),
            dict(kind="first_flight", site="LFBO", date="2026-09-15", registration="F-XXXX",
                 msn_hint=None, confidence="medium"),
            dict(kind="first_flight", site="LFBO", date="2026-03-01", registration="F-EARLY",
                 msn_hint=None, confidence="medium"),   # outside reference period
        ]
        phils = dict(coverage={"from": "2026-09-01", "to": "2026-12-26"},
                     first_flights=[
                         dict(site="toulouse", date="2026-09-02", msn="13493",
                              test_registration="F-WWIG", registration="G-ZONB"),
                         dict(site="toulouse", date="2026-10-01", msn="99999",
                              test_registration="F-NOPE", registration="G-NOPE")],
                     deliveries=[])
        rec = lifecycle.reconcile(events, phils)
        ff = rec["first_flight"]
        self.assertEqual(ff["inferred_total"], 3)
        self.assertEqual(ff["inferred_in_period"], 2)
        self.assertEqual(ff["matched"], 1)
        self.assertEqual(ff["precision"], 0.5)
        self.assertEqual(ff["recall"], 0.5)
        self.assertEqual(ff["comparable_sites"], ["toulouse"])

    def test_reconcile_requires_comparable_coverage(self):
        events = [dict(kind="first_flight", site="LFBO", date="2026-09-01",
                       registration="F-WWIG", msn_hint=None, confidence="high")]
        phils = dict(coverage={"from": "2026-09-01", "to": "2026-12-26"},
                     first_flights=[dict(site="toulouse", date="2026-09-01", msn="1",
                                         test_registration="F-WWIG", registration="G-X")],
                     deliveries=[])
        # toulouse coverage below the threshold -> excluded from the denominator
        cov = {"LFBO": dict(coverage=0.2, dates=["2026-09-01"]),
               "KBFM": dict(coverage=1.0, dates=[]),
               "CYMX": dict(coverage=1.0, dates=[])}
        ff = lifecycle.reconcile(events, phils, cov)["first_flight"]
        self.assertEqual(ff["comparable_sites"], [])
        self.assertEqual(ff["excluded_sites"], ["toulouse"])
        self.assertEqual(ff["inferred_in_period"], 0)
        self.assertEqual(ff["reference"], 0)
        self.assertIsNone(ff["precision"])
        # with comparable coverage the event is scored
        cov["LFBO"] = dict(coverage=1.0, dates=["2026-09-01"])
        ff = lifecycle.reconcile(events, phils, cov)["first_flight"]
        self.assertEqual(ff["comparable_sites"], ["toulouse"])
        self.assertEqual(ff["inferred_in_period"], 1)
        self.assertEqual(ff["matched"], 1)
        self.assertEqual(ff["precision"], 1.0)

    def test_reconcile_restricts_uncovered_dates(self):
        events = [dict(kind="first_flight", site="LFBO", date="2026-09-02",
                       registration="F-WWIG", msn_hint=None, confidence="high")]
        phils = dict(coverage={"from": "2026-09-01", "to": "2026-12-26"},
                     first_flights=[dict(site="toulouse", date="2026-09-02", msn="1",
                                         test_registration="F-WWIG", registration="G-X")],
                     deliveries=[])
        cov = {"LFBO": dict(coverage=1.0, dates=["2026-09-01"])}  # 09-02 not observed
        ff = lifecycle.reconcile(events, phils, cov)["first_flight"]
        self.assertEqual(ff["inferred_in_period"], 0)
        self.assertEqual(ff["reference"], 0)

    def test_denominator_restricted_to_comparable_sites(self):
        events = [
            dict(kind="first_flight", site="LFBO", date="2026-09-01",
                 registration="F-WWIG", msn_hint=None, confidence="high"),
            # Hamburg is not covered by the reference -> excluded from the denominator
            dict(kind="first_flight", site="EDHI", date="2026-09-02",
                 registration="D-AVXX", msn_hint=None, confidence="high"),
        ]
        phils = dict(coverage={"from": "2026-09-01", "to": "2026-12-26"},
                     first_flights=[dict(site="toulouse", date="2026-09-01", msn="1",
                                         test_registration="F-WWIG", registration="G-X")],
                     deliveries=[])
        ff = lifecycle.reconcile(events, phils)["first_flight"]
        self.assertEqual(ff["inferred_total"], 2)
        self.assertEqual(ff["inferred_in_period"], 1)
        self.assertEqual(ff["precision"], 1.0)
        self.assertEqual(ff["comparable_sites"], ["toulouse"])


class InferredExperiment(unittest.TestCase):
    def _snap(self, uid="u1", airport="LFBO", probs=None):
        return dict(aircraft={uid: dict(through="2026-09-19", airport=airport,
                                        probabilities=probs or {"7": 0.3})})

    def _row(self, **kw):
        base = dict(id="u1", airport="LFBO", maker="Airbus", programme="A320 family",
                    through="2026-12-26", vintage="2026-12-27",
                    coverage_start="2026-09-01", first="2026-09-01", hex="a1",
                    observed_until="2026-12-26")
        base.update(kw)
        return base

    def test_missing_delivery_is_unknown_not_negative(self):
        cov = cov_doc(LFBO=("2026-09-20", "2026-09-27"))
        feed: dict = dict(issued="2026-09-20",
                          aircraft=[self._row(observed_until="2026-09-05")])
        snap = self._snap()
        # no delivery and no observation coverage after the cutoff -> unknown
        self.assertEqual(
            lifecycle_backtest.evaluate_inferred(snap, feed, "2026-09-20", cov), [])
        # observed at/after the cutoff -> negative
        feed["aircraft"][0]["observed_until"] = "2026-10-01"
        rec = lifecycle_backtest.evaluate_inferred(snap, feed, "2026-09-20", cov)
        self.assertEqual(len(rec), 1)
        self.assertEqual(rec[0]["y"], 0)
        # a factory-origin delivery on/before the cutoff -> positive
        feed["aircraft"][0]["delivered"] = "2026-09-25"
        rec = lifecycle_backtest.evaluate_inferred(snap, feed, "2026-09-20", cov)
        self.assertEqual(rec[0]["y"], 1)

    def test_symmetric_complete_observation_window(self):
        cov = cov_doc(LFBO=("2026-09-20", "2026-09-27"))
        snap = self._snap()
        # positive: delivered within the window, observed through the delivery
        feed: dict = dict(issued="2026-09-20", aircraft=[
            self._row(delivered="2026-09-25", observed_until="2026-09-25")])
        rec = lifecycle_backtest.evaluate_inferred(snap, feed, "2026-09-20", cov)
        self.assertEqual(rec[0]["y"], 1)
        # positive whose observation ends before the delivery: incomplete window
        feed = dict(issued="2026-09-20", aircraft=[
            self._row(delivered="2026-09-25", observed_until="2026-09-10")])
        self.assertEqual(
            lifecycle_backtest.evaluate_inferred(snap, feed, "2026-09-20", cov), [])
        # negative also needs observation through the cutoff (09-27)
        feed = dict(issued="2026-09-20",
                    aircraft=[self._row(observed_until="2026-09-26")])
        self.assertEqual(
            lifecycle_backtest.evaluate_inferred(snap, feed, "2026-09-20", cov), [])

    def test_mixed_airport_coverage_never_extends_eligibility(self):
        snap = dict(aircraft={
            "u1": dict(through="2026-09-19", airport="LFBO", probabilities={"7": 0.3}),
            "u2": dict(through="2026-09-19", airport="KBFM", probabilities={"7": 0.3}),
        })
        feed = dict(issued="2026-09-20", aircraft=[
            self._row(),
            self._row(id="u2", airport="KBFM", hex="a2"),
        ])
        cov = cov_doc(LFBO=("2026-09-20", "2026-09-27"),
                      KBFM=["2026-09-20", "2026-09-21"])
        recs = lifecycle_backtest.evaluate_inferred(snap, feed, "2026-09-20", cov)
        # LFBO is mature through the cutoff; KBFM's own coverage is not, and
        # LFBO's coverage must never extend KBFM eligibility
        self.assertEqual([r["id"] for r in recs], ["u1"])

    def test_incomplete_horizon_is_excluded(self):
        snap = self._snap(probs={"7": 0.3, "14": 0.4})
        feed = dict(issued="2026-09-20", aircraft=[self._row()])
        cov = cov_doc(LFBO=("2026-09-20", "2026-09-29"))  # 7d ok, 14d not
        recs = lifecycle_backtest.evaluate_inferred(snap, feed, "2026-09-20", cov)
        self.assertEqual([r["days"] for r in recs], [7])

    def test_ungated_outcomes_are_never_scored(self):
        feed = dict(issued="2026-09-20", aircraft=[self._row()])
        snap = self._snap()
        self.assertEqual(
            lifecycle_backtest.evaluate_inferred(snap, feed, "2026-09-20", None), [])

    def test_missing_or_invalid_coverage_is_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "cov.json"
            self.assertEqual(lifecycle_backtest.load_coverage(p), (None, "missing"))
            p.write_text("{not json")
            self.assertEqual(lifecycle_backtest.load_coverage(p), (None, "invalid"))
            p.write_text(json.dumps({"sites": {}}))
            self.assertEqual(lifecycle_backtest.load_coverage(p), (None, "invalid"))
            p.write_text(json.dumps({"sites": {"LFBO": {"dates": []}}}))
            self.assertEqual(lifecycle_backtest.load_coverage(p), (None, "invalid"))
            p.write_text(json.dumps({"sites": {"LFBO": {"dates": ["2026-09-01"]}}}))
            doc, status = lifecycle_backtest.load_coverage(p)
            self.assertEqual(status, "ok")
            assert doc is not None
            self.assertIn("LFBO", doc["sites"])

    def test_excluded_site_metrics_recomputed_after_filtering(self):
        rows = []
        for site, prefix in (("LFBO", "l"), ("EDHI", "e")):
            for i in range(12):
                rows.append(dict(
                    id=f"Airbus|A320 family|{prefix}p{i}", airport=site,
                    maker="Airbus", programme="A320 family", msn=f"{prefix}p{i}",
                    through="2026-12-26", vintage="2026-12-27",
                    coverage_start="2026-06-01", first="2026-06-01",
                    hex=f"{prefix}p{i}", observed_until="2027-01-30"))
            rows.append(dict(
                id=f"Airbus|A320 family|{prefix}s", airport=site,
                maker="Airbus", programme="A320 family", msn=f"{prefix}s",
                through="2026-12-26", vintage="2026-12-27",
                coverage_start="2026-06-01", first="2026-09-01",
                hex=f"{prefix}s", observed_until="2027-01-30"))
        feed = dict(issued="2026-12-27", aircraft=rows)
        coverage = {"sites": {
            "LFBO": {"dates": day_range("2026-09-01", "2027-01-30")},
            "EDHI": {"dates": day_range("2026-09-01", "2026-09-05")},
        }}
        out = lifecycle_backtest.run_inferred(
            feed, "2026-12-01", "2026-12-01", coverage=coverage, progress_every=0)
        self.assertTrue(out["gated"])
        self.assertEqual(out["comparable_sites"], ["LFBO"])
        self.assertEqual(out["excluded_sites"], ["EDHI"])
        # counts recomputed on the filtered set: 13 LFBO aircraft, 1 supported;
        # EDHI is excluded
        self.assertEqual(out["active_aircraft_days"], 13)
        self.assertEqual(out["supported_aircraft_days"], 1)
        self.assertEqual(out["coverage"], round(1 / 13, 4))
        self.assertEqual(out["unique_aircraft"], 1)
        # ungated run: no records and accuracy withheld
        ungated = lifecycle_backtest.run_inferred(
            feed, "2026-12-01", "2026-12-01", coverage=None, progress_every=0)
        self.assertFalse(ungated["gated"])
        self.assertIsNone(ungated["skill"])
        self.assertEqual(ungated["records"], 0)

    def test_expanded_feed_carries_observation_coverage(self):
        events = [
            dict(kind="first_flight", identity="a1#0", icao="a1", site="LFBO",
                 date="2026-09-01", maker="Airbus", programme="A320 family", confidence="high"),
            dict(kind="delivery_candidate", identity="a1#0", date="2026-09-20"),
        ]
        identities = {"a1#0": dict(last="2026-10-05")}
        feed = lifecycle_backtest.expanded_feed(events, identities, "2026-12-27")
        assert feed is not None
        r = feed["aircraft"][0]
        self.assertEqual(r["id"], "Airbus|A320 family|a1#0")
        self.assertEqual(r["observed_until"], "2026-10-05")
        self.assertEqual(r["delivered"], "2026-09-20")
        self.assertEqual(r["hex"], "a1")


if __name__ == "__main__":
    unittest.main()
