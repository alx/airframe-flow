from datetime import date
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import polars as pl

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/processing"))
import diagnose_fal as diag

DAY = date(2026, 12, 9)


def sample(callsign="ABC123"):
    daily = pl.DataFrame(dict(icao=["a"], date=[str(DAY)], registration=["N123"],
                              actype=["B38M"], callsign=[""]))
    points = pl.DataFrame(dict(icao=["a", "a"], actype=["B38M"] * 2,
                               callsign=["", callsign], source=["adsb_icao"] * 2,
                               stale=[False, False], ts_utc=[0, 60], dist_km=[1., 2.],
                               on_ground=[True, False], alt_ft=[None, 800],
                               vrate_fpm=[None, 600], gs_kt=[20, 120]))
    return daily, points


class Diagnostic(unittest.TestCase):
    def test_selection_loss_and_late_boeing_callsign(self):
        report = diag.diagnose("KRNT", DAY, *sample())
        self.assertEqual(report["before"]["programme_departures"], 1)
        self.assertEqual(report["after"]["programme_departures"], 0)
        self.assertEqual(report["excluded_prefixes"]["ABC"], 1)
        kept = diag.diagnose("KRNT", DAY, *sample("BOE123"))
        self.assertEqual(kept["after"]["programme_departures"], 1)
        self.assertEqual(kept["excluded_programme_addresses"], 0)

    def test_empty_and_stale_are_distinct(self):
        daily, points = sample()
        empty = diag.diagnose("ZSPD", DAY, daily.clear(), points.clear())
        self.assertFalse(empty["refill"])
        self.assertEqual(empty["before"]["positions"], 0)
        stale = diag.diagnose("ZBTJ", DAY, daily, points.with_columns(pl.lit(True).alias("stale")))
        self.assertEqual(stale["local_stale"], 2)
        self.assertEqual(stale["fresh_direct_local"], 0)
        self.assertNotEqual(stale["findings"], empty["findings"])

    def test_single_download_including_disabled_sites(self):
        def parse(parser, raw, stage, code, radius, ds):
            pair = diag.fleet.paths(stage, ds)
            for frame, path in zip(sample(), pair):
                frame.write_parquet(path)
            return pair

        with tempfile.TemporaryDirectory() as folder, \
                patch.object(diag.fleet, "DATA", Path(folder)), \
                patch.object(diag.ingest_day, "_parser_path"), \
                patch.object(diag.fleet, "download") as download, \
                patch.object(diag.fleet, "check_space"), \
                patch.object(diag.fleet, "parse", side_effect=parse), patch("builtins.print"):
            report = diag.run(DAY, diag.DEFAULTS, None, {"preferred_pod": "prod"})
            download.assert_called_once()
            self.assertEqual([r["airport"] for r in report["airports"]],
                             ["KRNT", "KPAE", "KCHS", "ZBTJ", "ZSPD", "LFBO"])
            self.assertEqual(list(Path(folder).iterdir()), [])
