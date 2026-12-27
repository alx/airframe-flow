"""Validation v2: skill scores, calibration, CIs, publication-aware truncation.

Regression tests pin the bias guards: baselines use only matured and
available outcomes, observation windows must be complete for both outcomes,
deliveries before the forecast data cutoff are excluded, and model and
baselines are always scored on the identical sample.
"""

import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/processing"))
import radar_validation  # noqa: E402

from radar import backtest, validate  # noqa: E402


def rec(issued, uid, p, y, days=7, airport="LFBO", programme="A320 family",
        delivered_pub=None):
    return dict(issued=issued, id=uid, days=days, p=p, y=y,
                airport=airport, programme=programme,
                delivered_pub=delivered_pub)


class Metrics(unittest.TestCase):
    def test_wilson(self):
        lo, hi = validate.wilson(5, 10)
        self.assertIsNotNone(lo)
        self.assertIsNotNone(hi)
        assert lo is not None and hi is not None
        self.assertLess(lo, 0.5)
        self.assertGreater(hi, 0.5)
        self.assertEqual(validate.wilson(0, 0), (None, None))
        self.assertEqual(validate.wilson(10, 10)[1], 1.0)

    def test_baseline_uses_only_matured_outcomes(self):
        # 11-01 records (h=7) mature on 11-08; not usable before 11-09.
        rows = [
            rec("2026-11-01", "a", 0.5, 1),
            rec("2026-11-01", "b", 0.5, 0),
            rec("2026-11-05", "c", 0.5, 0),
            rec("2026-11-10", "d", 0.5, 0),
        ]
        out = {r["id"]: r for r in validate.with_baselines(rows)}
        self.assertIsNone(out["a"]["naive"])
        self.assertIsNone(out["c"]["naive"])   # 11-01 outcomes not matured yet
        self.assertEqual(out["d"]["naive"], 0.5)
        self.assertEqual(out["d"]["cohort"], 0.5)

    def test_baseline_defers_late_published_delivery(self):
        # outcome matured on 11-08 but the delivery was published 11-20
        rows = [
            rec("2026-11-01", "a", 0.5, 1, delivered_pub="2026-11-20"),
            rec("2026-11-10", "b", 0.5, 0),
            rec("2026-11-25", "c", 0.5, 0),
        ]
        out = {r["id"]: r for r in validate.with_baselines(rows)}
        self.assertIsNone(out["b"]["naive"])    # delivery not yet published
        self.assertEqual(out["c"]["naive"], 0.5)

    def test_skill_perfect_model_beats_naive(self):
        rows = [rec("2026-11-01", f"a{i}", 1.0, 1) for i in range(4)]
        rows += [rec("2026-11-01", f"b{i}", 0.0, 0) for i in range(4)]
        rows += [rec("2026-11-10", f"c{i}", 1.0, 1) for i in range(4)]
        s = validate.skill(rows, horizons=(7,))[0]
        # only the 11-10 records have a matured baseline; model and baselines
        # are scored on that same sample
        self.assertEqual(s["n"], 4)
        self.assertEqual(s["brier"], 0.0)
        self.assertEqual(s["bss_naive"], 1.0)

    def test_calibration_bins(self):
        rows = [rec("2026-11-01", "a", 0.1, 0), rec("2026-11-01", "b", 0.9, 1)]
        bins = {b["lo"]: b for b in validate.calibration(rows, horizons=(7,))[7]}
        self.assertEqual(bins[0.0]["n"], 1)
        self.assertEqual(bins[0.0]["observed"], 0)
        self.assertEqual(bins[0.8]["n"], 1)
        self.assertEqual(bins[0.8]["observed"], 1)

    def test_breakdown_scores_model_and_baselines_on_identical_samples(self):
        rows = [rec("2026-11-01", f"a{i}", 1.0, 1) for i in range(2)]
        rows += [rec("2026-11-01", f"b{i}", 0.0, 0) for i in range(2)]
        # early issue without a matured baseline -> excluded from every metric
        rows += [rec("2026-11-02", "early", 0.5, 1)]
        rows += [rec("2026-11-10", "late1", 1.0, 1),
                 rec("2026-11-10", "late2", 0.0, 0)]
        bd = validate.breakdown(rows, "programme", horizons=(7,))
        self.assertEqual(bd[0]["n"], 2)
        self.assertEqual(bd[0]["aircraft"], 2)
        self.assertEqual(bd[0]["brier"], 0.0)
        self.assertIsNotNone(bd[0]["naive_brier"])
        self.assertIsNotNone(bd[0]["cohort_brier"])
        self.assertEqual(bd[0]["bss_naive"], 1.0)

    def test_bootstrap_ci_is_deterministic_and_brackets(self):
        rows = [rec("2026-11-01", str(i), 0.5, i % 2) for i in range(20)]
        a = validate.bootstrap_ci(rows, validate.brier, n=200, seed=1)
        b = validate.bootstrap_ci(rows, validate.brier, n=200, seed=1)
        self.assertEqual(a, b)
        assert a[0] is not None and a[1] is not None
        self.assertLessEqual(a[0], a[1])


class BiasGuards(unittest.TestCase):
    def full(self, delivered=None, delivered_source=None, through="2026-12-26"):
        return dict(issued=through, aircraft=[
            dict(id="a", first="2026-11-01", delivered=delivered,
                 delivered_source=delivered_source, through=through,
                 airport="LFBO", programme="A320 family", maker="Airbus"),
        ])

    def snap(self, through="2026-12-09", probs=None):
        return dict(aircraft={"a": dict(
            airport="LFBO", programme="A320 family", maker="Airbus",
            through=through, probabilities=probs or {"7": 0.5})})

    def test_evaluate_requires_complete_window_for_positives(self):
        # delivered 12-03 (<= cutoff 12-17) but the feed coverage stops at 12-05
        full = self.full(delivered="2026-12-03",
                         delivered_source="https://philsairlinefleetnews.co.uk/2026/12/03/x",
                         through="2026-12-05")
        recs = backtest.evaluate(self.snap(), full, "2026-12-10")
        self.assertEqual(recs, [])

    def test_evaluate_scores_negative_when_window_complete(self):
        full = self.full(delivered="2026-12-20",
                         delivered_source="https://philsairlinefleetnews.co.uk/2026/12/20/x")
        recs = backtest.evaluate(self.snap(), full, "2026-12-10")
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["y"], 0)
        self.assertEqual(recs[0]["delivered"], "2026-12-20")

    def test_evaluate_excludes_delivery_before_data_cutoff(self):
        # delivered 11-28 <= the issue's data cutoff 12-09: not a valid forecast
        full = self.full(delivered="2026-11-28",
                         delivered_source="https://philsairlinefleetnews.co.uk/2026/11/28/x")
        recs = backtest.evaluate(self.snap(through="2026-12-09"), full, "2026-12-10")
        self.assertEqual(recs, [])


class PublicationAware(unittest.TestCase):
    def doc(self) -> dict:
        return dict(issued="2026-12-10", aircraft=[
            dict(id="a", first="2026-12-07", first_source=
                 "https://philsairlinefleetnews.co.uk/2026/12/11/airline-fleet-news-7th-december-2026",
                 delivered="2026-12-09", delivered_source=
                 "https://philsairlinefleetnews.co.uk/2026/12/09/airline-fleet-news-9th-december-2026",
                 through="2026-12-10", vintage="2026-12-10", airport="LFBO",
                 maker="Airbus", programme="A320 family", coverage_start="2026-09-01", hex="abc"),
            dict(id="b", first="2026-12-01", first_source=
                 "https://philsairlinefleetnews.co.uk/2026/12/01/airline-fleet-news-1st-december-2026",
                 through="2026-12-10", vintage="2026-12-10", airport="LFBO",
                 maker="Airbus", programme="A320 family", coverage_start="2026-09-01", hex="def"),
        ])

    def test_pub_date_parsing(self):
        self.assertEqual(str(backtest.pub_date(
            "https://philsairlinefleetnews.co.uk/2026/10/02/x")), "2026-10-02")
        self.assertIsNone(backtest.pub_date(None))

    def test_late_published_event_is_hidden(self):
        # issue on 2026-12-08: event dated 12-07 but published 12-11
        plain = backtest.truncate(self.doc(), "2026-12-08")
        assert plain is not None
        self.assertEqual({r["id"] for r in plain["aircraft"]}, {"a", "b"})
        aware = backtest.truncate(self.doc(), "2026-12-08", publication=True)
        assert aware is not None
        self.assertEqual({r["id"] for r in aware["aircraft"]}, {"b"})
        # a post dated 12-11 is only visible to issues from 12-12 onward
        same_day = backtest.truncate(self.doc(), "2026-12-11", publication=True)
        assert same_day is not None
        self.assertNotIn("a", {r["id"] for r in same_day["aircraft"]})
        later = backtest.truncate(self.doc(), "2026-12-12", publication=True)
        assert later is not None
        self.assertIn("a", {r["id"] for r in later["aircraft"]})

    def test_delivery_after_coverage_end_is_hidden(self):
        doc = self.doc()
        doc["aircraft"][1]["delivered"] = "2026-12-12"
        doc["aircraft"][1]["delivered_source"] = (
            "https://philsairlinefleetnews.co.uk/2026/12/12/airline-fleet-news-12th-december-2026")
        t = backtest.truncate(doc, "2026-12-10", publication=True)
        assert t is not None
        row = next(r for r in t["aircraft"] if r["id"] == "b")
        self.assertNotIn("delivered", row)


class ValidationPipeline(unittest.TestCase):
    """Dynamic coverage range, weekly/daily modes, trends and regressions."""

    def doc(self, to="2026-12-26"):
        return {"coverage": {"from": "2026-09-01", "to": to}}

    def test_walk_dates_come_from_coverage(self):
        dates, start, end = radar_validation.walk_dates(
            self.doc(), date(2026, 12, 27))
        self.assertEqual((str(start), str(end)), ("2026-09-01", "2026-12-26"))
        self.assertEqual(len(dates), 117)

    def test_walk_dates_cap_at_yesterday(self):
        dates, _, end = radar_validation.walk_dates(
            self.doc(to="2027-01-10"), date(2026, 12, 27))
        self.assertEqual(str(end), "2026-12-26")
        self.assertEqual(dates[-1], "2026-12-26")

    def test_matured_dates_cover_all_four_horizons(self):
        dates = radar_validation.matured_dates(date(2026, 12, 20), date(2026, 12, 21))
        self.assertEqual([str(d) for d in dates],
                         ["2026-10-22", "2026-11-21", "2026-12-07", "2026-12-14"])
        # a two-day advance yields two dates per horizon
        dates = radar_validation.matured_dates(date(2026, 12, 20), date(2026, 12, 22))
        self.assertEqual(len(dates), 8)

    def test_merge_state_accumulates_and_dedupes(self):
        r1 = dict(issued="2026-12-14", id="a", days=7, p=0.2, y=1)
        r2 = dict(issued="2026-12-07", id="b", days=14, p=0.4, y=0)
        cov1 = [dict(issued="2026-12-14", active=10, supported=4)]
        cov2 = [dict(issued="2026-12-07", active=8, supported=3)]
        state = radar_validation.merge_state(None, [r1], cov1)
        state = radar_validation.merge_state(state, [r1, r2], cov2)  # r1 duplicate
        self.assertEqual(len(state["records"]), 2)
        self.assertEqual(set(state["dates"]), {"2026-12-14", "2026-12-07"})
        self.assertEqual(radar_validation.state_coverage(state), (18, 7, 0.3889))

    def test_assess_distinguishes_insufficient_history(self):
        report = self.report(n=0)
        status, regs = radar_validation.assess(report, None)
        self.assertEqual((status, regs), ("insufficient_history", []))
        # a previous entry with no comparable sample is still insufficient history
        prev = dict(coverage=0.45, horizons={str(h): dict(n=0) for h in (7, 14, 30, 60)})
        status, regs = radar_validation.assess(report, prev)
        self.assertEqual((status, regs), ("insufficient_history", []))
        # comparable samples -> ok or regression
        ok = self.report(n=100, mp=0.2, rr=0.3)
        prev_ok = dict(coverage=0.45, horizons={"7": dict(n=100, mean_prediction=0.2,
                                                          reported_rate=0.3),
                                                "14": dict(n=0), "30": dict(n=0),
                                                "60": dict(n=0)})
        self.assertEqual(radar_validation.assess(ok, prev_ok), ("ok", []))
        bad = self.report(coverage=0.30, n=100, mp=0.2, rr=0.3)
        status, regs = radar_validation.assess(bad, prev_ok)
        self.assertEqual(status, "regression")
        self.assertEqual({r["kind"] for r in regs}, {"coverage"})

    def test_pick_mode_weekly_then_daily(self):
        with tempfile.TemporaryDirectory() as td:
            trends = Path(td) / "trends.jsonl"
            self.assertEqual(radar_validation.pick_mode(trends, date(2026, 12, 27)), "weekly")
            trends.write_text(json.dumps(
                {"mode": "weekly", "run_at": "2026-12-27T05:00:00Z"}) + "\n")
            self.assertEqual(radar_validation.pick_mode(trends, date(2026, 12, 27)), "daily")
            self.assertEqual(radar_validation.pick_mode(trends, date(2027, 1, 4)), "weekly")

    def report(self, coverage=0.45, n=100, mp=0.2, rr=0.3):
        def h(days, n_=n, mp_=mp, rr_=rr):
            if not n_:
                return dict(days=days, n=0, aircraft=0, mean_prediction=None,
                            reported_rate=None, brier=None, bss_naive=None, bss_cohort=None)
            return dict(days=days, n=n_, aircraft=10, mean_prediction=mp_,
                        reported_rate=rr_, brier=0.2, bss_naive=0.0, bss_cohort=0.0)
        return dict(walk={"coverage": coverage},
                    skill=[h(7), h(14, 0), h(30, 0), h(60, 0)])

    def test_regressions_detected(self):
        prev = dict(coverage=0.50, horizons={
            "7": dict(n=100, mean_prediction=0.30, reported_rate=0.30),
            "14": dict(n=0), "30": dict(n=0), "60": dict(n=0)})
        cur = self.report(coverage=0.40, n=100, mp=0.15, rr=0.30)
        kinds = {r["kind"] for r in radar_validation.regressions(cur, prev)}
        self.assertEqual(kinds, {"coverage", "calibration"})
        self.assertEqual(radar_validation.regressions(cur, None), [])

    def test_sample_loss_is_a_regression(self):
        prev = dict(coverage=0.45, horizons={
            "7": dict(n=50, mean_prediction=0.2, reported_rate=0.3),
            "14": dict(n=0), "30": dict(n=0), "60": dict(n=0)})
        cur = self.report(coverage=0.45, n=0)
        kinds = {r["kind"] for r in radar_validation.regressions(cur, prev)}
        self.assertEqual(kinds, {"sample"})

    def test_sample_loss_is_regression_even_without_comparable_horizon(self):
        prev = dict(coverage=0.45, horizons={
            "7": dict(n=50, mean_prediction=0.2, reported_rate=0.3),
            "14": dict(n=0), "30": dict(n=0), "60": dict(n=0)})
        cur = self.report(coverage=0.45, n=0)
        status, regs = radar_validation.assess(cur, prev)
        self.assertEqual(status, "regression")
        self.assertEqual({r["kind"] for r in regs}, {"sample"})

    def test_daily_dates_include_newly_available_issue_dates(self):
        # coverage 12-20 -> 12-22: new issue dates 12-21, 12-22 plus the
        # matured dates for every horizon
        dates = [str(d) for d in radar_validation.daily_dates(
            date(2026, 12, 20), date(2026, 12, 22))]
        self.assertIn("2026-12-21", dates)
        self.assertIn("2026-12-22", dates)
        self.assertIn("2026-12-15", dates)   # 7d maturity
        self.assertIn("2026-12-08", dates)   # 14d
        self.assertIn("2026-11-22", dates)   # 30d
        self.assertIn("2026-10-23", dates)   # 60d

    def test_merge_added_counts_unique_additions(self):
        r1 = dict(issued="2026-12-14", id="a", days=7, p=0.2, y=1)
        r2 = dict(issued="2026-12-07", id="b", days=14, p=0.4, y=0)
        cov = [dict(issued="2026-12-14", active=10, supported=4)]
        state, added = radar_validation.merge_added(None, [r1, r2], cov)
        self.assertEqual(added, 2)
        state, added = radar_validation.merge_added(state, [r1, r2], cov)
        self.assertEqual(added, 0)     # duplicates are not new records

    def test_manual_range_does_not_touch_state_or_trends(self):
        import subprocess
        with tempfile.TemporaryDirectory() as td:
            doc = Path(td) / "doc.json"
            doc.write_text(json.dumps({
                "coverage": {"from": "2026-12-01", "to": "2026-12-10"},
                "generated_at": "2026-12-11T00:00:00Z", "source": "test",
                "first_flights": [{
                    "date": "2026-12-02", "site": "toulouse", "msn": "1",
                    "registration": "F-WAAA", "test_registration": "F-WAAA",
                    "text": "ATR 72-600 F-WAAA (1) made its first flight at Toulouse (TLS)."}],
                "deliveries": []}))
            out = Path(td) / "validation"
            run = subprocess.run(
                [sys.executable, str(ROOT / "scripts/processing/radar_validation.py"),
                 "--doc", str(doc), "--from", "2026-12-05", "--to", "2026-12-06",
                 "--report", str(out)],
                capture_output=True, text=True, timeout=180)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertTrue(list(out.glob("manual-*.json")))
            self.assertFalse((out / "trends.jsonl").exists())
            self.assertFalse((out / "state.json").exists())
            self.assertFalse(list(out.glob("report-*.json")))

    def test_summary_line_is_concise_and_complete(self):
        line = radar_validation.summary_line(dict(
            mode="weekly", status="ok",
            dates={"start": "2026-09-01", "end": "2026-12-26"},
            walk={"records": 2332, "unique_aircraft": 110, "coverage": 0.3597,
                  "new_records": 2332},
            skill=[dict(days=7, n=1404, aircraft=108, brier=0.1839, bss_naive=0.069),
                   dict(days=14, n=0)],
            regressions=[]))
        self.assertTrue(line.startswith("validation mode=weekly status=ok"))
        self.assertIn("coverage=0.3597", line)
        self.assertIn("new=2332", line)
        self.assertIn("7d:n=1404,ac=108", line)
        self.assertIn("14d:n=0", line)
        self.assertIn("regressions=0", line)
