import unittest

from scripts.processing.build_portal import landing_rows, landing_scorecard


class PortalTest(unittest.TestCase):
    def test_outlook_rounds_without_changing_archive(self):
        rows = [{"maker": "Boeing", "expected": 51.1},
                {"maker": "Airbus", "expected": 63.7}]
        self.assertEqual(landing_rows(rows), [{"maker": "Airbus", "expected": 64}])
        self.assertEqual(rows[1]["expected"], 63.7)

    def test_only_airbus_and_gaps_match_displayed_counts(self):
        other = {"maker": "ATR", "site": "toulouse"}
        airbus = {"maker": "Airbus", "site": "toulouse"}
        replay = dict(airbus, expected=11.5, actual=12, gap=0.5)
        pending = dict(airbus, expected=6.5, actual=None, gap=None)
        report = landing_scorecard({
            "pace": [other, dict(airbus, expected=[796.1, 800.5], actual=709)],
            "activity": [other, airbus],
            "benchmark": {"rows": [other, airbus]},
            "replay": {"rows": [other, replay]},
            "issues": [{"rows": [other]}, {"rows": [other, pending]}],
        })
        pace, = report["pace"]
        self.assertEqual(pace["expected"], [796, 801])
        self.assertEqual(pace["gap"], [-92, -87])
        self.assertEqual(report["activity"], [airbus])
        self.assertEqual(report["benchmark"]["rows"], [airbus])
        self.assertEqual(report["replay"]["rows"], [dict(replay, expected=12, gap=0)])
        self.assertEqual(report["issues"], [{"rows": [dict(pending, expected=7)]}])
