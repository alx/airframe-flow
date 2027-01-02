"""Run a miniature offline publisher without accessing the real fleet store."""
import fcntl
import io
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import polars as pl

from scripts.processing import airframes, msn_sources

ROOT = Path(__file__).resolve().parents[1]


class Refill(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in ("config/assembly.json", "config/sites.yaml", "config/classification_rules.yaml",
                     "data/reference/identity.json", *("scripts/processing/" + s + ".py" for s in
                     ("msn_sources", "msn_refill", "industrial_scope", "siteconfig", "airframes"))):
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, target)
        self.store = self.root / "data/assembly/msn"
        self.path = self.store / "current.sqlite"
        self.zip = self.root / "faa.zip"
        with zipfile.ZipFile(self.zip, "w") as archive:
            archive.writestr("ACFTREF.txt", "CODE,MFR,\n001,BOEING,\n")
            archive.writestr("MASTER.txt",
                "N-NUMBER,SERIAL NUMBER,MFR MDL CODE,CERT ISSUE DATE,STATUS CODE,MODE S CODE HEX,NAME,\n"
                "123AB,01234,001,20260102,M,A123AB,Owner Name,\n"
                "124AB,1234,001,20260105,V,A123AC,Owner Name,\n"
                "125AB,777,001,20260101,R,A123AD,Owner Name,\n")
        sky = self.root / "sky.csv"
        sky.write_text("'icao24','registration','manufacturername','serialnumber'\n"
                       "'a123ab','N123AB','Boeing','99999'\n")
        self.opts = ["--faa", str(self.zip), "--as-of", "2026-01-08", "--opensky", str(sky)]
        folder = self.root / "data/sites/renton/derived/daily"
        folder.mkdir(parents=True)
        for day, addr, reg in [(1, "a123ab", "N123AB"), (2, "a123ab", "N123AB"),
                               (3, "a123ab", "N456CD"), (4, "a123ad", "N125AB"),
                               (5, "a123ac", "N124AB"), (9, "a123ab", "N123AB")]:
            ds = f"2026-01-{day:02d}"
            pl.DataFrame(dict(date=[ds], icao=[addr], registration=[reg], callsign=["BOE1"],
                              actype=["B38M"], industrial_v1=[True])).write_parquet(folder / (ds+".parquet"))
        feed = self.root / "data/reference/phils/deliveries.json"
        feed.parent.mkdir(parents=True)
        feed.write_text(json.dumps({"deliveries": [
            dict(site="renton", manufacturer="Boeing", msn="1234", date="2026-01-05",
                 registration="N124AB", source_url="https://example.org")]}))

    def cli(self, *args, status=0):
        proc = subprocess.run([sys.executable, "scripts/processing/msn_refill.py", *args],
                              cwd=self.root, capture_output=True, text=True, timeout=40)
        self.assertEqual(proc.returncode, status, proc.stderr)
        return proc.stdout

    def test_refill_and_replay(self):
        self.cli(*self.opts)
        self.assertFalse(self.path.exists())
        for _ in range(2):
            self.cli("--apply")
            self.assertIn("MSN_VERIFIED", self.cli("--verify"))
        report = json.loads((self.store / "report.json").read_text())
        self.assertEqual(report["sites"]["renton"]["matched"], 2)
        self.assertEqual(report["opensky_candidates"], 1)
        self.assertEqual(report["reported_deliveries"], 1)
        self.assertEqual(report["alias_changes"], 1)
        self.assertNotIn("Owner Name", (self.store / "faa-2026-01-08.jsonl").read_text())
        refs = airframes.registry_references(self.path)
        day = [dict(date="2026-01-02", icao="a123ab", registration="N123AB")]
        self.assertFalse(list(airframes.reconcile("renton", day, refs, {}, cutoff="2026-01-08")))
        self.assertEqual(list(airframes.reconcile("renton", day, refs, {}, cutoff="2026-01-09"))[0][:2],
                         ("boeing", "1234"))
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT msn FROM airframe").fetchall(), [("1234",)])
        self.zip.write_bytes(b"broken")
        self.cli(*self.opts, "--apply", status=1)
        self.cli("--verify")

    def test_provider_conflict(self):
        folder = self.store / "imports"
        folder.mkdir(parents=True)
        (folder / "test.csv").write_text(
            "manufacturer,msn,icao24,registration,valid_from,valid_to,known_on,source\n"
            "Boeing,9876,a123ab,N123AB,2026-01-02,2026-01-02,2026-01-02,Test\n")
        self.cli(*self.opts, "--apply")
        report = json.loads((self.store / "report.json").read_text())
        self.assertEqual(report["conflicts"], 1)
        self.assertEqual(report["sites"]["renton"]["matched"], 1)

    def test_busy(self):
        lock = self.root / "data/manifests/backfill.lock"
        lock.parent.mkdir()
        with lock.open("w") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            self.cli("--apply", status=3)
            self.assertFalse(self.path.exists())

    def test_source_schema(self):
        self.assertIsNone(msn_sources.identity("Boeing", "UNKNOWN", "a123ab", "N123AB"))
        self.assertIsNone(msn_sources.identity("Airbus Helicopters", "100", "123456", "F-ABCD"))
        with self.assertRaises(ValueError):
            list(msn_sources.records(io.StringIO("bad\n"), ["icao24"]))

    def test_historical_airbus(self):
        with zipfile.ZipFile(self.zip, 'w') as archive:
            archive.writestr('ACFTREF.txt', 'CODE,MFR,MODEL\n001,AIRBUS,A321-271NX\n')
            archive.writestr('MASTER.txt', 'N-NUMBER,SERIAL NUMBER,MFR MDL CODE,CERT ISSUE DATE,STATUS CODE,MODE S CODE HEX\n')
            archive.writestr('DEREG.txt',
                'N-NUMBER,SERIAL-NUMBER,MFR-MDL-CODE,CERT-ISSUE-DATE,STATUS-CODE,MODE S CODE HEX,CANCEL-DATE,NAME\n'
                '123AB,01234,001,20260102,V,A123AB,20260103,Hidden\n'
                '124AB,1235,001,20260102,V,A123AC,20260111,Hidden\n'
                '125AB,1236,001,20260102,V,A123AD,20260101,Hidden\n')
        rows = list(msn_sources.faa(self.zip, '2026-01-08'))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['model'], 'A321-271NX')
        self.assertNotIn('Hidden', str(rows))
        obs = [dict(date=f'2026-01-0{i}', registration='N123AB', icao='a123ab') for i in [1,2,3]]
        matched = list(airframes.reconcile('mobile', obs, rows, {}))
        self.assertEqual([r[:3] for r in matched], [('airbus', '1234', '2026-01-02')])
        self.assertFalse(list(airframes.reconcile('mobile', obs, rows, {}, cutoff='2026-01-08')))
