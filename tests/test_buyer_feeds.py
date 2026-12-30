import shutil
import tempfile
from dataclasses import replace
import unittest
from datetime import date, timedelta
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from scripts import buyer_feeds as feeds
from scripts.event_diff import changes


class BuyerFeeds(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "dist/public"
        self.site = self.root / "toulouse"
        self.data = self.site / "data"
        self.api = self.site / "api/v1"
        (self.data / "downloads").mkdir(parents=True)
        (self.api / "movements").mkdir(parents=True)
        for folder in (self.root, self.site):
            (folder / "index.html").write_text("<main id=main>Home</main>")
        self.day = "2025-12-31"
        self.series = dict(meta=dict(tier="public", cutoff="2026-01-01"),
                           dates=[self.day], test_flight_candidates=[1])
        feeds.save(self.data / "daily.json", self.series)
        feeds.save(self.data / "coverage.json", dict(freshness=dict(
            coverage_pct=90, last_observed=self.day, receiver_gap="unknown")))
        feeds.save(self.api / "coverage.json", {self.day: "summary"})
        feeds.save(self.api / "manifest.json", dict(tier="public", revision="base", sha256={}))
        self.leg = dict(leg_id="x", date=self.day, icao="000abc", quality="partial")
        self.part = self.api / "movements" / (self.day + ".parquet")
        pq.write_table(pa.Table.from_pylist([self.leg], schema=feeds.LEG), self.part)
        (self.data / "downloads/events.csv").write_text(
            "date,icao,registration,event_type,actype,callsign\n2025-12-31,000abc,F-WWAA,first_observation,A359,AIB01\n")
        exit_leg = dict(self.leg, origin="LFBO", destination="EGLL")
        feeds.save(self.data / "industrial.json", dict(tier="public", as_of=self.day,
                   attribution="adsb.lol", daily=[], aircraft=[dict(actype="A359", events=[exit_leg])]))

    def test_build(self):
        feeds.build(self.root)
        self.assertIn(self.day, (self.site / "index.html").read_text())
        # The landing page keeps its own layout: no data-coverage aside on top.
        self.assertNotIn("<aside", (self.root / "index.html").read_text())
        latest = feeds.load(self.api / "latest.json")
        self.assertEqual(latest["schema_version"], 1)
        for name, checksum in feeds.load(self.api / "manifest.json")["sha256"].items():
            self.assertEqual(feeds.digest(self.api / name), checksum)
        self.assertEqual(pq.read_table(self.api / "legs.parquet")["icao"].to_pylist(), ["000abc"])
        events = feeds.load(self.api / "events.json")
        self.assertEqual(len(events), 2)
        self.assertIn("exit/x", events)
        self.assertFalse(list(changes(events, events)))
        self.assertEqual([x["action"] for x in changes({"a": 1, "b": 2}, {"b": 3, "c": 1})],
                         ["remove", "revise", "add"])

    def test_backfill_has_own_events_and_baseline_without_airbus_reference(self):
        for slug, code, model in (("renton", "KRNT", "B38M"), ("everett", "KPAE", "B77W")):
            site = self.root / slug
            shutil.copytree(self.site, site)
            (site / "data/downloads/events.csv").write_text(
                "date,icao,registration,event_type,actype,callsign\n"
                f"{self.day},000abc,N123,first_observation,{model},BOE15\n"
                f"{self.day},000def,N124,first_observation,{model},UAL15\n"
                f"{self.day},000fff,F-WWAA,first_observation,A359,AIB01\n")
            data = feeds.load(site / "data/industrial.json")
            plane = data["aircraft"][0]
            plane["actype"] = model
            leg = plane["events"][0]
            plane["events"].extend([dict(leg, origin=code, leg_id="local"),
                                    dict(leg, origin=code, destination=code, leg_id="loop")])
            feeds.save(site / "data/industrial.json", data)
        baseline = self.root.parents[1] / "data/manifests/public-events/renton.json"
        baseline.parent.mkdir(parents=True)
        feeds.save(baseline, {})
        feeds.build(self.root)
        catalogue = self.root / "api/v1/latest.json"
        self.assertEqual(len(feeds.load(catalogue)["sites"]), 3)
        for entry in feeds.load(catalogue)["sites"]:
            self.assertEqual(feeds.digest(catalogue.parent / entry["manifest"]), entry["sha256"])
        for slug in ("renton", "everett"):
            api = self.root / slug / "api/v1"
            latest = feeds.load(api / "latest.json")
            self.assertEqual(latest["manufacturers"], ["Boeing"])
            self.assertEqual(latest["status"], "backfill")
            self.assertNotIn("backtest.json", latest["sha256"])
            records = feeds.load(api / "events.json")
            self.assertEqual(set(records), {"first/2025-12-31/000abc", "exit/local"})
            self.assertEqual(records["exit/local"]["manufacturer"], "Boeing")
            delta = feeds.load(api / "event-diff.json")
            self.assertEqual(len(delta["changes"]), 2 if slug == "renton" else 0)

    def test_no_benchmark_for_mixed_site_or_unverified_maker(self):
        site = feeds.siteconfig.load_site("toulouse")
        self.assertIsNone(feeds.benchmark_for(replace(site, manufacturers=("Airbus", "ATR"))))
        self.assertIsNone(feeds.benchmark_for(replace(site, manufacturers=("Other",))))
        self.assertIsNone(feeds.benchmark_for(replace(site, status="backfill")))

    def test_programme_commissioning_date(self):
        site = feeds.siteconfig.load_site("everett")
        rows = "date,icao,registration,event_type,actype,callsign\n"
        dates = {"2026-11-30", "2026-12-01"}
        for stamp in dates:
            rows += f"{stamp},000abc,N123,first_observation,B38M,BOE15\n"
        (self.data / "downloads/events.csv").write_text(rows)
        events = feeds.events(self.data, {"aircraft": []}, dates, site)
        self.assertEqual(list(events), ["first/2026-12-01/000abc"])

    def test_event_delta_and_rollback(self):
        previous = self.root / "previous.json"
        feeds.save(self.api / "events.json", {})
        feeds.save(previous, {"old": self.leg})
        feeds.event_delta(self.api, previous, "2026-01-01")
        delta = feeds.load(self.api / "event-diff.json")
        self.assertEqual(delta["base_sha256"], feeds.digest(previous))
        self.assertEqual(delta["changes"][0]["action"], "remove")
        feeds.event_delta(self.api, previous, self.day)
        delta = feeds.load(self.api / "event-diff.json")
        self.assertIsNone(delta["base_sha256"])
        self.assertEqual(delta["changes"], [])

    def test_overnight(self):
        row = dict(self.leg, arr_ts=1767225600)
        pq.write_table(pa.Table.from_pylist([row], schema=feeds.LEG), self.part)
        with self.assertRaisesRegex(ValueError, "overnight"):
            feeds.build(self.root)

    def test_wrong_tier(self):
        self.series["meta"]["tier"] = "subscriber"
        feeds.save(self.data / "daily.json", self.series)
        with self.assertRaisesRegex(ValueError, "mixed"):
            feeds.build(self.root)

    def test_backtest_support(self):
        dates = [(date(2026, 1, 1) + timedelta(days=i)).isoformat() for i in range(304)]
        days = [dict(date=d, exits=i, coverage="full") for i, d in enumerate(dates)]
        daily = dict(dates=dates, test_flight_candidates=list(range(304)))
        result = feeds.comparison(daily, dict(daily=days), feeds.siteconfig.load_site("toulouse"))
        self.assertEqual(sum(m["deliveries"] for m in result["months"]), 621)
        self.assertEqual(result["statistics"]["exits"]["n"], 9)
        self.assertIsNotNone(result["statistics"]["exits"]["pearson_r"])
        days[45]["coverage"] = "summary"
        daily["test_flight_candidates"][45] = None
        result = feeds.comparison(daily, dict(daily=days), feeds.siteconfig.load_site("toulouse"))
        self.assertIsNone(result["months"][1]["candidate_days"])
        self.assertIsNone(result["months"][2]["exits"])
