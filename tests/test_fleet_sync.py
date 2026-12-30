import gzip
import json
import os
from datetime import date
from pathlib import Path
import sys
import tempfile
from typing import Any, cast
import unittest
from unittest.mock import patch

import polars as pl

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/processing"))
import aircraft_probability as model
import fleet_sync as fleet

DS = "2026-12-09"
RELEASE = {"preferred_pod": "prod", "pods": {"prod": {"total_bytes": 100}}}


def fake_parse(parser, raw, stage, code, radius, ds):
    daily, points = fleet.paths(stage, ds)
    pl.DataFrame(dict(icao=["a"], date=[ds], actype=["AT76"],
                      registration=["F-WWAB"])).write_parquet(daily)
    pl.DataFrame(dict(icao=["a"]*2, registration=["F-WWAB"]*2, actype=["AT76"]*2,
                      callsign=["EVX"]*2, lat=[43.63]*2, lon=[1.35]*2, source=["adsb_icao"]*2,
                      stale=[False]*2, ts_utc=[0, 60], dist_km=[1, 2], on_ground=[True, False],
                      alt_ft=[None, 1100], vrate_fpm=[None, 600], gs_kt=[20, 120])).write_parquet(points)
    return daily, points


def fake_fleet(parser, raw, stage, radii, ds, workers):
    pairs = {}
    for code, radius in radii.items():
        (stage / code).mkdir()
        pairs[code] = fake_parse(parser, raw, stage / code, code, radius, ds)
    return pairs


class Sync(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        guard = patch.object(fleet, "check_space")
        guard.start()
        self.addCleanup(guard.stop)
        mock = patch.multiple(fleet, DATA=self.root, STORE=self.root / "assembly",
                              MANIFESTS=self.root / "manifests")
        mock.start()
        self.addCleanup(mock.stop)
        fleet.STORE.mkdir()
        self.sites = {key: (fleet.STORE / key / "daily", radius)
                      for key, (_, radius) in fleet.targets().items()}

    def test_one_download_resume_and_revision(self):
        self.assertEqual(len(self.sites), 8)
        self.assertEqual(sorted(fleet.disabled()),
                         ["UHKD", "UIIR", "UWKG", "ZBTJ", "ZSPD"])
        with patch.object(fleet, "download", return_value=self.root) as get, \
                patch.object(fleet, "parse_fleet", side_effect=fake_fleet):
            fleet.process(DS, RELEASE, self.sites, self.sites, None)
            self.assertEqual(get.call_count, 1)
            self.assertFalse(fleet.pending(DS, RELEASE, self.sites))
            row = json.loads(fleet.marker("LFBO", DS).read_text())
            self.assertEqual(row["type_matches"][0]["registration"], "F-WWAB")
            fleet.paths(self.sites["KRNT"][0], DS)[1].unlink()
            self.assertEqual(fleet.pending(DS, RELEASE, self.sites), ["KRNT"])
            newer = dict(RELEASE, pods={"prod": {"total_bytes": 105}})
            self.assertEqual(len(fleet.pending(DS, newer, self.sites)), len(self.sites))

    def test_single_scan_resume_after_one_invalid_output(self):
        sites = {code: self.sites[code] for code in ("EDHI", "KRNT", "KCHS")}

        def broken(*args):
            pairs = fake_fleet(*args)
            pairs["KRNT"][0].write_bytes(b"truncated")
            return pairs

        with patch.object(fleet, "download", return_value=self.root) as get, \
                patch.object(fleet, "parse_fleet", side_effect=broken) as scan:
            with self.assertRaises(pl.exceptions.PolarsError):
                fleet.process(DS, RELEASE, sites, sites, None, workers=2)
            get.assert_called_once()
            scan.assert_called_once()
        gaps = fleet.pending(DS, RELEASE, sites)
        self.assertEqual(gaps, ["KRNT"])
        self.assertFalse(list(fleet.STORE.glob("stage-*")))
        with patch.object(fleet, "download", return_value=self.root), \
                patch.object(fleet, "parse_fleet", side_effect=fake_fleet) as scan:
            fleet.process(DS, RELEASE, gaps, sites, None, workers=2)
            self.assertEqual(list(scan.call_args.args[3]), gaps)
        self.assertFalse(fleet.pending(DS, RELEASE, sites))

    def test_timer_windows(self):
        from datetime import datetime, timezone
        def fits(h, m, samples=()):
            return fleet.window_open(datetime(2026, 12, 9, h, m, tzinfo=timezone.utc), samples)
        self.assertTrue(fits(4, 25))
        self.assertFalse(fits(4, 26))
        self.assertFalse(fits(5, 0))
        self.assertTrue(fits(5, 2))
        self.assertFalse(fits(12, 30, [900]))
        self.assertTrue(fits(12, 30, [900] * 3))
        self.assertFalse(fits(12, 30, [900] * 8 + [1800] * 2))
        self.assertFalse(fits(13, 1))
        self.assertTrue(fits(23, 59))

    def test_loop_releases_lock_and_stops(self):
        import fcntl
        sites = {"EDHI": self.sites["EDHI"]}
        releases = {DS: RELEASE, "2026-12-08": RELEASE}
        fleet.MANIFESTS.mkdir()
        checks = []

        def available(*args):
            with (fleet.MANIFESTS / "backfill.lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            checks.append(True)
            return True

        with patch.object(fleet, "targets", return_value=sites), \
                patch.object(fleet, "window_open", side_effect=available), \
                patch.object(fleet.subprocess, "run") as probe, \
                patch.object(fleet, "inventory", return_value=releases), \
                patch.object(fleet.ingest_day, "_parser_path"), \
                patch.object(fleet, "download", return_value=self.root) as get, \
                patch.object(fleet, "parse_fleet", side_effect=fake_fleet), \
                patch.object(sys, "argv", ["fleet_sync.py", "--apply", "--loop"]):
            probe.return_value.returncode = 1
            fleet.main()
        self.assertEqual(len(checks), 2)
        self.assertEqual(get.call_count, 2)
        self.assertEqual(json.loads((fleet.STORE / "sync.json").read_text())["outstanding"], {})

    def test_download_accepts_rejected_non_trace_members(self):
        # The archive ships ~51 members outside traces/ and acas/; extraction
        # rejects them by design and the day is still complete (status ready).
        def fake_run(cmd, check):
            out = Path(cmd[cmd.index("--out") + 1])
            fleet.write(out / "manifests/downloads" / f"{DS}.json",
                        {"status": "ready",
                         "extract": {"files": 100, "bytes": 1, "skipped": 0,
                                     "rejected": 51}})
        with patch.object(fleet.subprocess, "run", side_effect=fake_run):
            raw = fleet.download(self.root, DS, RELEASE)
        self.assertTrue(raw.is_relative_to(self.root))

    def test_download_requires_ready_manifest(self):
        def fake_run(cmd, check):
            out = Path(cmd[cmd.index("--out") + 1])
            fleet.write(out / "manifests/downloads" / f"{DS}.json",
                        {"status": "extracted",
                         "extract": {"files": 100, "rejected": 0}})
        with patch.object(fleet.subprocess, "run", side_effect=fake_run):
            with self.assertRaises(RuntimeError):
                fleet.download(self.root, DS, RELEASE)

    def test_busy_lock_exits_3(self):
        # A concurrent fleet run holding the lock must not crash the daily
        # publisher: it exits 3 so the timer treats it as a quiet skip.
        import fcntl
        lock = self.root / "manifests" / "backfill.lock"
        lock.parent.mkdir(parents=True, exist_ok=True)
        with lock.open("a") as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with patch.object(sys, "argv", ["fleet_sync.py", "--preflight"]):
                with self.assertRaises(SystemExit) as ctx:
                    fleet.main()
        self.assertEqual(ctx.exception.code, 3)

    def test_parser_error_is_not_complete(self):
        with patch.object(fleet, "download", return_value=self.root), \
                patch.object(fleet, "parse_fleet", side_effect=ValueError("truncated")):
            with self.assertRaises(ValueError):
                fleet.process(DS, RELEASE, ["EDHI"], self.sites, None)
        self.assertFalse(fleet.marker("EDHI", DS).exists())

    def test_legacy_and_late_release(self):
        fake_parse(None, None, self.root, "LFBO", 30, DS)
        sites = {"LFBO": (self.root, 30)}
        with patch.object(fleet, "download") as get:
            fleet.process(DS, RELEASE, sites, sites, None)
            get.assert_not_called()
        late = dict(RELEASE, pods={"prod": {"published_at": "2027-01-03"}})
        days = {"2026-11-01": RELEASE, "2026-11-02": RELEASE, DS: late,
                "2027-01-02": RELEASE}
        selected = fleet.queue(days, self.sites, True, date(2027, 1, 4))
        self.assertEqual([x[0] for x in selected], ["2027-01-02", DS, "2026-11-02"])

    def test_inventory_rollover_and_pod_selection(self):
        for year, ds in [(2026, "2026-12-31"), (2027, "2027-01-02")]:
            fleet.write(fleet.MANIFESTS / fleet.inventory_name(year),
                        {"days": {ds: RELEASE, f"{year}-01-01": {"pods": {"staging": {}}}}})
        self.assertEqual(list(fleet.inventory(date(2026, 12, 31), date(2027, 1, 3))),
                         ["2026-12-31", "2027-01-02"])

    def test_private_model_requires_unambiguous_registration(self):
        ref = self.root / "reference/phils/deliveries.json"
        fleet.write(ref, dict(coverage={"from": DS, "to": DS}, generated_at=DS,
                              first_flights=[dict(site="toulouse", msn="123", text="ATR 72-600",
                                                  date=DS, test_registration="F-WWAB")],
                              deliveries=[]))
        def address(hexes):
            matches = [dict(programme="ATR 72", registration="F-WWAB", hex=h) for h in hexes]
            fleet.write(fleet.marker("LFBO", DS), dict(pod="prod", type_matches=matches))
            model.refresh(self.root, fleet.STORE, date(2026, 12, 10))
            report = json.loads((fleet.STORE / "probabilities.json").read_text())["reports"][0]
            return report["aircraft"][0]["hex"]
        self.assertEqual(address(["a"]), "a")
        self.assertIsNone(address(["a", "b"]))

    def test_evidence_falls_back_to_daily_identity(self):
        import polars as pl
        daily = self.root / "derived/daily"
        daily.mkdir(parents=True)
        # wrong type code (A388) but the registration is the test registration
        pl.DataFrame(dict(icao=["38087a"], registration=["F-WWAJ"], actype=["A388"],
                          callsign=["AIB01AJ"])).write_parquet(daily / f"{DS}.parquet")
        # registration and type null; the serial is embedded in the callsign
        pl.DataFrame(dict(icao=["39951b"], registration=[None], actype=[None],
                          callsign=["13440R3A"])).write_parquet(daily / "2026-12-04.parquet")
        # an ambiguous registration must stay unmatched
        pl.DataFrame(dict(icao=["aaa111", "bbb222"], registration=["F-WWZZ", "F-WWZZ"],
                          actype=["A320", "A320"], callsign=["X", "Y"])).write_parquet(
            daily / "2026-12-05.parquet")
        self.assertEqual(model.evidence(self.root, fleet.STORE, "LFBO", DS,
                                        "A320 family", "F-WWAJ", "13471"), "38087a")
        self.assertEqual(model.evidence(self.root, fleet.STORE, "LFBO", "2026-12-04",
                                        "A320 family", "F-WZLL", "13440"), "39951b")
        self.assertIsNone(model.evidence(self.root, fleet.STORE, "LFBO", "2026-12-05",
                                         "A320 family", "F-WWZZ", "99999"))

    @unittest.skipUnless(os.getenv("FLEET_TEST_PARSER"), "Rust integration job")
    def test_overlapping_circles_and_remote_boundaries(self):
        from polars.testing import assert_frame_equal
        parser = Path(os.environ["FLEET_TEST_PARSER"]).resolve()
        raw = self.root / "raw"
        raw.mkdir()
        reference = self.root / "reference"
        reference.mkdir()
        (reference / "airports.json").write_text(json.dumps([
            dict(icao=code, cc="US", lat=site["lat"], lon=site["lon"])
            for code, site in fleet.assembly.AIRPORTS.items() if code in ("KRNT", "KPAE")]))
        trace = dict(icao="abcdef", r="N123", t="B38M", timestamp=1796795800,
                     trace=[[t, lat, -122.24, alt, 100, 90, 0, 500, None, "adsb_icao"]
                            for t, lat, alt in [(0, 47.49, "ground"), (60, 47.68, 1200),
                                                (300, 47.91, "ground")]])
        (raw / "trace_full_abcdef.json").write_bytes(gzip.compress(json.dumps(trace).encode()))
        radii = {"KRNT": 30, "KPAE": 30, "KCHS": 15}
        with patch.object(fleet.subprocess, "run", wraps=fleet.subprocess.run) as invoke:
            pairs = fleet.parse_fleet(parser, raw, self.root, radii, DS, 2)
            invoke.assert_called_once()
        for code, pair in pairs.items():
            single = fleet.parse(parser, raw, self.root / "single", code, radii[code], DS)
            for old, new in zip(single, pair):
                assert_frame_equal(pl.read_parquet(old), pl.read_parquet(new), check_exact=True)
            self.assertEqual(pl.read_parquet(pair[1]).height, 0 if code == "KCHS" else 2)
            if code != "KCHS":
                row = pl.read_parquet(pair[0]).row(0, named=True)
                self.assertEqual((row["dep_in_region"], row["arr_in_region"]),
                                 (code == "KRNT", code == "KPAE"))

    @unittest.skipUnless(os.getenv("FLEET_TEST_PARSER"), "Rust integration job")
    def test_real_parser(self):
        parser = Path(os.environ["FLEET_TEST_PARSER"]).resolve()
        raw = self.root / "raw"
        raw.mkdir()
        trace = dict(icao="38933b", r="F-WWAB", t="AT76", timestamp=1796795800,
                     trace=[[32,43.63,1.35,"ground",0,230,0,None,None,"adsb_icao",None,None,None,None],
                            [70,43.63,1.35,1200,150,90,0,1200,None,"adsb_icao",None,None,None,None]])
        (raw / "trace_full_38933b.json").write_bytes(gzip.compress(json.dumps(trace).encode()))
        with patch.object(fleet, "download", return_value=raw):
            fleet.process(DS, RELEASE, self.sites, self.sites, parser, workers=2)
        self.assertFalse(fleet.pending(DS, RELEASE, self.sites))
        self.assertEqual(json.loads(fleet.marker("LFBO", DS).read_text())["departures"], 1)
        self.assertEqual(json.loads(fleet.marker("EDHI", DS).read_text())["rows"], 0)


class Probability(unittest.TestCase):
    def test_maturity_and_evidence(self):
        def event(msn, day):
            return dict(site="LFBO", msn=str(msn), text="ATR 72-600", date=day,
                        test_registration="F-WWAB")
        doc = dict(coverage={"from": "2026-09-01", "to": "2026-11-30"},
                   generated_at="2026-12-01",
                   first_flights=[event(i, "2026-09-01") for i in range(10)]
                   + [event(11, "2026-11-20"), event(12, "2026-11-01")],
                   deliveries=[event(i, "2026-09-20") for i in range(5)]
                   + [event(11, "2026-12-03")])
        def result(address):
            report = model.score(doc, date(2026, 11, 30), {}, lambda *args: address)
            rows = cast(list[dict[str, Any]], report["aircraft"])
            return next(x for x in rows if x["msn"] == "11")
        self.assertEqual(result("a")["peers"], 10)
        self.assertEqual(result("a")["probability_30d"], 0.5)
        self.assertIsNone(result(None)["probability_30d"])
        self.assertIsNone(model.estimate(5, [3] + [None]*9)["probability_30d"])


class RunParserGateTest(unittest.TestCase):
    """One corrupt trace in a valid release must not fail the whole day."""

    def _cmd(self, stats: dict, warn: int = 0) -> list[str]:
        code = ("import json,sys;"
                f"print(json.dumps({stats!r}));"
                f"sys.stderr.write('warning: cannot read x: corrupt deflate\\n' * {warn})")
        return [sys.executable, "-c", code]

    def _stats(self, **kw) -> dict:
        base = dict(files=1000, points_total=100, points_kept=10, points_rejected=0,
                    unreadable=0, rows=10, daily_aircraft=1, seconds=0.1)
        base.update(kw)
        return base

    def test_small_unreadable_share_is_tolerated(self):
        out = fleet.run_parser(self._cmd(self._stats(unreadable=1), warn=1),
                               "2026-05-04", "KCHS")
        self.assertEqual(out["points_total"], 100)

    def test_large_unreadable_share_fails(self):
        with self.assertRaises(RuntimeError):
            fleet.run_parser(self._cmd(self._stats(unreadable=50)), "2026-05-04", "KCHS")

    def test_zero_points_fails(self):
        with self.assertRaises(RuntimeError):
            fleet.run_parser(self._cmd(self._stats(points_total=0)), "2026-05-04", "KCHS")

    def test_old_parser_without_counter_falls_back_to_stderr(self):
        stats = self._stats()
        stats.pop("unreadable")
        with self.assertRaises(RuntimeError):
            fleet.run_parser(self._cmd(stats, warn=1), "2026-05-04", "KCHS")
        out = fleet.run_parser(self._cmd(stats), "2026-05-04", "KCHS")
        self.assertEqual(out["points_total"], 100)
