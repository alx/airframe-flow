import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from scripts.airframe_pages import build
from scripts.processing.airframes import rebuild, resolve


class Airframes(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.data = self.root / "toulouse/data"
        self.data.mkdir(parents=True)
        self.day = "2026-12-15"
        self.addresses = ["3977db", "abb123", "aa0001"]
        (self.data / "aircraft.json").write_text(json.dumps({
            "meta": {"cutoff": "2026-12-20"},
            "aircraft": [{"icao": addr} for addr in self.addresses]}))
        self.rows = [dict(icao=addr, date=self.day, callsign="TEST",
                          callsigns="TEST|ABC", registration=f"REG-{i}")
                     for i, addr in enumerate(self.addresses)]
        self.refs = [dict(icao=addr, known_on=self.day, source="registry",
                          manufacturer=make, msn="00701")
                     for addr, make in zip(self.addresses, ["Airbus", "AIRBUS", "Boeing"])]

    def history(self):
        return list(resolve("toulouse", self.data, self.rows, self.refs))

    def test_composite_key_and_rebuild(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        self.rows[1]["date"] = self.refs[1]["known_on"] = "2026-12-16"
        for _ in range(2):
            self.assertEqual(len(rebuild(db, self.history())), 6)
        self.assertEqual(db.execute("SELECT * FROM airframe ORDER BY 1").fetchall(),
                         [("airbus", "701"), ("boeing", "701")])
        self.assertEqual(db.execute("SELECT count(DISTINCT icao) FROM history "
                                    "WHERE manufacturer='Airbus'").fetchone()[0], 2)
        rebuild(db, [])
        self.assertEqual(db.execute("SELECT count(*) FROM history").fetchone()[0], 0)

    def test_conflict_reuse_and_cutoff(self):
        self.refs.append(dict(self.refs[0], msn="702"))
        self.rows[1]["date"] = "2026-12-16"
        self.refs[2]["known_on"] = "2026-12-20"
        self.refs[2]["valid_from"] = self.day
        self.refs[2]["valid_to"] = "2026-12-31"
        self.assertEqual(self.history(), [])
        self.refs[2]["known_on"] = self.day
        self.rows[2]["date"] = "2026-12-20"
        self.assertEqual(self.history(), [])

    def test_news_requires_unique_dated_registration(self):
        self.refs = []
        path = self.data / "reference/phils/deliveries.json"
        path.parent.mkdir(parents=True)
        event = dict(date=self.day, site="toulouse", test_registration="REG-0",
                     source_url="https://example.org", msn="702")
        path.write_text(json.dumps({"first_flights": [event]}))
        self.assertEqual({r[:2] for r in self.history()}, {("airbus", "702")})
        self.rows[1]["registration"] = "REG-0"
        self.assertEqual(self.history(), [])

    def test_legacy_bundle_links_and_sitemap(self):
        path = self.root / "toulouse/aircraft/3977db/index.html"
        path.parent.mkdir(parents=True)
        path.write_text("<main></main>")
        (self.root / "index.html").write_text("<main></main>")
        sitemap = self.root / "sitemap.xml"
        sitemap.write_text('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"/>')
        (self.data / "events.json").write_text(json.dumps({"events": [
            dict(date=self.day, icao="3977db", callsign="<bad>")]}))
        build(self.root)
        build(self.root)
        route = "airframes/airbus/701/"
        html = (self.root / route / "index.html").read_text()
        self.assertIn("F-WCGO", html)
        self.assertIn("&lt;BAD&gt;", html)
        self.assertIn("../../../" + route, path.read_text())
        self.assertEqual(sitemap.read_text().count(route), 1)
        self.assertIn("../../../toulouse/aircraft/3977db/", html)
