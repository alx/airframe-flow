from datetime import date, datetime, timezone
import gzip
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/processing"))
import adsbx_boeing as adapter

DAY = date(2026, 12, 1)
STAMP = datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp()
OPS = """time,icao,operation,airport,flight,ac_type
2026-12-01 00:01:00,abcdef,takeoff,KRNT,BOE123,B38M
2026-12-01 01:01:00,abcdef,takeoff,KRNT,BOE123,B38M
2026-12-01 03:01:00,abcdef,landing,KRNT,BOE123,B38M
2026-12-01 05:22:00,abc000,takeoff,KRNT,ASA123,B38M
2026-12-01 06:12:00,abcdef,takeoff,KSEA,BOE123,B38M
"""


class Exchange(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / str(DAY)
        (self.folder / "traces").mkdir(parents=True)
        self.ops = self.folder / "operations.csv.gz"
        self.ops.write_bytes(gzip.compress(OPS.encode()))
        self.file = self.folder / "traces/trace_full_abcdef.json"
        self.data = json.dumps(dict(icao="abcdef", t="B38M", timestamp=STAMP, trace=[
            [0, 47.49, -122.21, "ground", 10, 90, 0, None, None, "adsb_icao"],
            [60, 47.49, -122.21, 850, 150, 90, 0, 800, {"flight": "BOE123"}, "adsb_icao"]
        ])).encode()
        self.file.write_bytes(gzip.compress(self.data))

    def test_denominator_and_repeated_takeoffs(self):
        totals, events = adapter.operations(self.ops, DAY)
        self.assertEqual(totals, {"KRNT": 3})
        self.assertEqual(len(events), 2)
        with self.assertRaises(ValueError):
            adapter.operations(self.ops, date(2026, 11, 1))

    def test_validate_payload_before_caching(self):
        self.assertEqual(adapter.trace(self.file, DAY, "abcdef"), self.data)
        self.file.write_bytes(self.data)
        self.assertEqual(adapter.trace(self.file, DAY, "abcdef"), self.data)
        with self.assertRaises(ValueError):
            adapter.trace(self.file, DAY, "000000")
        with self.assertRaises(ValueError):
            adapter.trace(self.file, date(2026, 10, 1), "abcdef")
        with self.assertRaises(FileNotFoundError):
            adapter.cached(self.root / "missing", "", True, None)
        with self.assertRaises(ValueError):
            adapter.run(date(2026, 12, 9), None)

    @unittest.skipUnless(os.getenv("FLEET_TEST_PARSER"), "Rust integration")
    def test_matching_windows_and_no_production_writes(self):
        with patch.object(adapter, "ROOT", self.root):
            result = adapter.run(DAY, Path(os.environ["FLEET_TEST_PARSER"]), True,
                                 self.folder / "traces")
        self.assertEqual(result["adsbx"], result["adsblol"])
        events = result["adsbx"]["KRNT"]["events"]
        self.assertEqual([e["departure"] for e in events], [True, False])
        self.assertTrue(events[0]["programme"])
        self.assertTrue(events[0]["retained_day"])
        self.assertEqual(set(p.name for p in self.folder.iterdir()),
                         {"comparison.json", "operations.csv.gz", "traces"})
