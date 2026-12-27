from datetime import date
import unittest

from scripts.processing.scorecard import benchmark


class SiteBenchmark(unittest.TestCase):
    def setUp(self):
        self.today = date(2026, 12, 27)
        def event(day, msn):
            return dict(site="mobile", text="A220-300", msn=msn, date=day)

        self.doc = dict(generated_at="2026-12-27", first_flights=[],
                        coverage={"from": "2026-10-25", "to": "2026-12-25"},
                        deliveries=[event("2026-10-25", "1"), event("2026-11-21", "2"),
                                    event("2026-11-22", "3"), event("2026-12-19", "3"),
                                    event("2026-12-20", "4")])

    def test_windows_and_deduplication(self):
        result = benchmark(self.doc, self.today)
        self.assertEqual(result["end"], "2026-12-19")
        self.assertEqual(result["split"], "2026-11-22")
        self.assertEqual(result["rows"][0]["deliveries"], [2, 1])
        self.assertEqual(result["rows"][0]["change"], -1)

    def test_no_partial_or_future_feed(self):
        self.assertIsNone(benchmark(self.doc, date(2026, 12, 26)))
        self.doc["coverage"]["from"] = "2026-10-26"
        self.assertIsNone(benchmark(self.doc, self.today))
