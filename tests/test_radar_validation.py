"""Validation v2: skill scores, calibration, CIs, publication-aware truncation."""

import unittest

from radar import backtest, validate


def rec(issued, uid, p, y, days=7, airport="LFBO", programme="A320 family"):
    return dict(issued=issued, id=uid, days=days, p=p, y=y,
                airport=airport, programme=programme)


class Metrics(unittest.TestCase):
    def test_wilson(self):
        lo, hi = validate.wilson(5, 10)
        self.assertLess(lo, 0.5)
        self.assertGreater(hi, 0.5)
        self.assertEqual(validate.wilson(0, 0), (None, None))
        self.assertEqual(validate.wilson(10, 10)[1], 1.0)

    def test_baselines_use_prior_issues_only(self):
        rows = [
            rec("2026-11-01", "a", 0.5, 1),
            rec("2026-11-01", "b", 0.5, 0),
            rec("2026-11-02", "a", 0.5, 1),
        ]
        out = validate.with_baselines(rows)
        first = [r for r in out if r["issued"] == "2026-11-01"]
        later = [r for r in out if r["issued"] == "2026-11-02"]
        self.assertTrue(all(r["naive"] is None for r in first))
        # 2026-11-02 sees only the 11-01 outcomes (mean 0.5), not its own y=1
        self.assertEqual(later[0]["naive"], 0.5)
        self.assertEqual(later[0]["cohort"], 0.5)

    def test_skill_perfect_model_beats_naive(self):
        rows = [rec("2026-11-01", str(i), 1.0, 1) for i in range(4)]
        rows += [rec("2026-11-01", str(10 + i), 0.0, 0) for i in range(4)]
        rows += [rec("2026-11-02", str(20 + i), 1.0, 1) for i in range(4)]
        s = validate.skill(rows, horizons=(7,))[0]
        self.assertEqual(s["brier"], 0.0)
        self.assertEqual(s["bss_naive"], 1.0)

    def test_calibration_and_breakdown(self):
        rows = [rec("2026-11-01", "a", 0.1, 0), rec("2026-11-01", "b", 0.9, 1)]
        cal = validate.calibration(rows, horizons=(7,))
        bins = {b["lo"]: b for b in cal[7]}
        self.assertEqual(bins[0.0]["n"], 1)
        self.assertEqual(bins[0.0]["observed"], 0)
        self.assertEqual(bins[0.8]["n"], 1)
        self.assertEqual(bins[0.8]["observed"], 1)
        bd = validate.breakdown(rows, "programme", horizons=(7,))
        self.assertEqual(bd[0]["group"], "A320 family")
        self.assertEqual(bd[0]["aircraft"], 2)

    def test_bootstrap_ci_is_deterministic_and_brackets(self):
        rows = [rec("2026-11-01", str(i), 0.5, i % 2) for i in range(20)]
        a = validate.bootstrap_ci(rows, validate.brier, n=200, seed=1)
        b = validate.bootstrap_ci(rows, validate.brier, n=200, seed=1)
        self.assertEqual(a, b)
        self.assertLessEqual(a[0], a[1])


class PublicationAware(unittest.TestCase):
    def doc(self):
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
        self.assertEqual({r["id"] for r in plain["aircraft"]}, {"a", "b"})
        aware = backtest.truncate(self.doc(), "2026-12-08", publication=True)
        self.assertEqual({r["id"] for r in aware["aircraft"]}, {"b"})
        # a post dated 12-11 is only visible to issues from 12-12 onward
        same_day = backtest.truncate(self.doc(), "2026-12-11", publication=True)
        self.assertNotIn("a", {r["id"] for r in same_day["aircraft"]})
        later = backtest.truncate(self.doc(), "2026-12-12", publication=True)
        self.assertIn("a", {r["id"] for r in later["aircraft"]})

    def test_delivery_after_coverage_end_is_hidden(self):
        doc = self.doc()
        doc["aircraft"][1]["delivered"] = "2026-12-12"
        doc["aircraft"][1]["delivered_source"] = (
            "https://philsairlinefleetnews.co.uk/2026/12/12/airline-fleet-news-12th-december-2026")
        t = backtest.truncate(doc, "2026-12-10", publication=True)
        row = next(r for r in t["aircraft"] if r["id"] == "b")
        self.assertNotIn("delivered", row)
