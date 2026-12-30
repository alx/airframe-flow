import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/processing"))
try:
    from export_site_data import build_coverage, observation_status
finally:
    sys.path.pop(0)


class ObservationStatus(unittest.TestCase):
    def test_rollover(self):
        dates = ["2026-12-31", "2027-01-01", "2027-01-02", "2027-01-03"]
        daily = [dict(date=dates[0], unique_aircraft=2), dict(date=dates[1], unique_aircraft=0)]
        inventory = {"days": {day: {"pods": {"prod": {}}} for day in dates}}
        coverage = build_coverage(inventory, dates[3])
        status = observation_status(daily, coverage, 66.7)
        self.assertEqual(status["last_observed"], dates[0])
        self.assertEqual(status["last_processed"], dates[1])
        self.assertEqual(status["last_available"], dates[2])
        self.assertEqual(status["missing_archive_days"], [dates[2]])
        self.assertEqual(status["receiver_gap"], "unknown")
        self.assertIsNone(observation_status([], {}, None)["last_observed"])
