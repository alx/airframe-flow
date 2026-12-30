"""Public-tier reference data must not leak the withheld recent window.

The phils trade-press reference and the portal outlook/scorecard are derived
from dated trade-press rows; the public build clips them at the tier cutoff
just like the archive data (no-leak gate, issue org-an13).
"""
import importlib.util
import json
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path
from typing import Any, cast

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "processing"))

from scripts.processing import outlook, scorecard  # noqa: E402


def _load(name, subdir):
    spec = importlib.util.spec_from_file_location(
        name, ROOT / "scripts" / subdir / (name + ".py"))
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {name}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


publish_phils = _load("publish_phils", "reference")

CUTOFF = "2026-12-21"


def phils_doc():
    return {
        "coverage": {"from": "2026-09-01", "to": "2026-12-27"},
        "deliveries_total": 3,
        "first_flights_total": 2,
        "deliveries_by_month": {"2026-11": {"toulouse": 1},
                                "2026-12": {"toulouse": 2}},
        "first_flights_by_month": {"2026-12": {"toulouse": 2}},
        "deliveries": [
            dict(date="2026-11-20", site="toulouse"),
            dict(date="2026-12-22", site="toulouse"),
            dict(date="2026-12-24", site="toulouse"),
        ],
        "first_flights": [
            dict(date="2026-12-22", site="toulouse"),
            dict(date="2026-12-26", site="toulouse"),
        ],
    }


class PhilsClipTest(unittest.TestCase):
    def test_clip_drops_withheld_rows_and_recomputes_counts(self):
        out = publish_phils.clip(phils_doc(), CUTOFF)
        self.assertEqual([r["date"] for r in out["deliveries"]], ["2026-11-20"])
        self.assertEqual(out["deliveries_total"], 1)
        self.assertEqual(out["first_flights"], [])
        self.assertEqual(out["first_flights_total"], 0)
        self.assertEqual(out["deliveries_by_month"], {"2026-11": {"toulouse": 1}})
        self.assertEqual(out["first_flights_by_month"], {})
        self.assertEqual(out["coverage"]["to"], "2026-12-20")
        self.assertEqual(out["cutoff"], CUTOFF)

    def test_clip_leaves_older_coverage_untouched(self):
        doc = phils_doc()
        doc["coverage"]["to"] = "2026-12-10"
        self.assertEqual(publish_phils.clip(doc, CUTOFF)["coverage"]["to"], "2026-12-10")

    def test_no_leak_gate_accepts_clipped_document(self):
        from scripts.validation import validate_data as vd
        leaks: list[str] = []
        vd._scan_json(publish_phils.clip(phils_doc(), CUTOFF), "phils", CUTOFF, leaks)
        self.assertEqual(leaks, [])
        leaks = []
        vd._scan_json(phils_doc(), "phils", CUTOFF, leaks)
        self.assertNotEqual(leaks, [])


class PortalTierTest(unittest.TestCase):
    @staticmethod
    def _issued() -> date:
        """The phils document's own date, so the test follows the data."""
        doc = json.loads((ROOT / "data/reference/phils/deliveries.json").read_text())
        return date.fromisoformat(doc["generated_at"][:10])

    def test_outlook_through_is_clipped_for_public(self):
        issued = self._issued()
        cutoff = (issued - timedelta(days=7)).isoformat()
        public = cast(dict[str, Any], outlook.build(issued, cutoff=cutoff))
        for row in public["sites"]:
            self.assertLess(row["through"], cutoff)
        self.assertTrue(public["sites"])
        full = cast(dict[str, Any], outlook.build(issued))
        self.assertTrue(all(r["through"] >= cutoff for r in full["sites"]))

    def test_scorecard_activity_end_is_clipped_for_public(self):
        issued = self._issued()
        cutoff = (issued - timedelta(days=7)).isoformat()
        current = outlook.build(issued, cutoff=cutoff)
        report = cast(dict[str, Any], scorecard.build(ROOT, current, cutoff=cutoff))
        self.assertTrue(report["activity"])
        for row in report["activity"]:
            self.assertLess(row["end"], cutoff)


if __name__ == "__main__":
    unittest.main()
