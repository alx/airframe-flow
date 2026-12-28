#!/usr/bin/env python3
"""Publish the trade-press phils reference JSON for one site tier.

The public tier withholds the rolling recent window (the same cutoff as the
archive data): delivery and first-flight rows dated on or after the cutoff are
dropped, totals and monthly counts are recomputed and coverage.to is clipped.
The subscriber tier copies the document unchanged.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "processing"))
from tiering import add_tier_args, resolve_cutoff  # noqa: E402

SRC = ROOT / "data" / "reference" / "phils" / "deliveries.json"


def _by_month(rows):
    out: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        out[(r.get("date") or "")[:7]][r.get("site")] += 1
    return {m: dict(c) for m, c in sorted(out.items())}


def clip(doc: dict, cutoff: str) -> dict:
    """The phils document restricted to dates strictly before the cutoff."""
    out = dict(doc)
    for key, count_key, month_key in (
            ("deliveries", "deliveries_total", "deliveries_by_month"),
            ("first_flights", "first_flights_total", "first_flights_by_month")):
        rows = [r for r in doc.get(key, []) if (r.get("date") or "") < cutoff]
        out[key] = rows
        out[count_key] = len(rows)
        out[month_key] = _by_month(rows)
    cov = dict(doc.get("coverage") or {})
    if cov.get("to") and cov["to"] >= cutoff:
        cov["to"] = (date.fromisoformat(cutoff) - timedelta(days=1)).isoformat()
    out["coverage"] = cov
    out["cutoff"] = cutoff
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--src", default=str(SRC))
    ap.add_argument("--out", required=True)
    add_tier_args(ap)
    args = ap.parse_args()
    cutoff = resolve_cutoff(args)
    src, out = Path(args.src), Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if cutoff is None:
        shutil.copyfile(src, out)
    else:
        doc = json.loads(src.read_text())
        out.write_text(json.dumps(clip(doc, cutoff), indent=1, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
