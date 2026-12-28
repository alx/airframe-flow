#!/usr/bin/env python3
"""Walk-forward backtest of the Radar daily survival forecast.

Compares the legacy identity evidence (the fleet audit's type_matches only)
with the daily-tier reconciliation, and the stale reference feed (through
2026-12-12) with the refreshed one. Every issue sees only reference events
dated on or before its coverage end; the reported outcome is read afterwards
and used for scoring only.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/processing"))
sys.path.insert(0, str(ROOT))

import aircraft_probability as model  # noqa: E402
import siteconfig  # noqa: E402
from radar import backtest, engine  # noqa: E402

DAY = timedelta(days=1)


def legacy_evidence(data, store, code, ds, family, registration, msn=None):
    """The pre-improvement evidence: check type_matches only."""
    path = store / "checks" / code / f"{ds}.json"
    if not path.exists():
        return None
    check = json.loads(path.read_text())
    if check.get("anomaly") or check["pod"] != "prod":
        return None
    addresses = {m["hex"] for m in check["type_matches"]
                 if m["programme"] == family and m["registration"] == registration}
    return next(iter(addresses)) if len(addresses) == 1 else None


def new_evidence(data, store, code, ds, family, registration, msn=None):
    return model.evidence(data, store, code, ds, family, registration, msn)


def feed(doc, today, evidence, cap=None) -> dict:
    """Build the Radar feed from the reference doc with the chosen evidence."""
    aliases = {sid: siteconfig.load_site(sid).icao for sid in siteconfig.site_ids()}
    start = date.fromisoformat(doc["coverage"]["from"])
    end = min(today - DAY, date.fromisoformat(doc["coverage"]["to"]))
    if cap:
        end = min(end, date.fromisoformat(cap))
    events: dict = defaultdict(dict)
    for key, label in (("first_flights", "first"), ("deliveries", "delivered")):
        for r in doc[key]:
            ident = model.identity(r, aliases)
            if not ident:
                continue
            d = date.fromisoformat(r["date"])
            if not (start <= d <= end):
                continue
            e = events[ident]
            if label not in e or r["date"] < e[label]:
                e[label] = r["date"]
                e[label + "_row"] = r
                e[label + "_source"] = r.get("source_url") or doc.get("source")
    rows: list[dict] = []
    for ident, e in events.items():
        if "first" not in e:
            continue
        code, maker, family, msn = ident
        row = e["first_row"]
        reg = row.get("test_registration") or row.get("registration")
        if reg and "*" in reg:
            reg = None
        hexid = evidence(ROOT / "data", ROOT / "data" / "assembly",
                         code, e["first"], family, reg, msn)
        r = dict(id="|".join((maker, family, msn)), airport=code, maker=maker,
                 programme=family, msn=msn, through=str(end),
                 vintage=doc["generated_at"], coverage_start=str(start),
                 first=e["first"], hex=hexid)
        if e.get("first_source"):
            r["first_source"] = e["first_source"]
        if "delivered" in e:
            r["delivered"] = e["delivered"]
            if e.get("delivered_source"):
                r["delivered_source"] = e["delivered_source"]
        rows.append(r)
    return dict(issued=str(today), aircraft=rows)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--from", dest="start", default="2026-11-15")
    ap.add_argument("--to", dest="end", default="2026-12-26")
    ap.add_argument("--evidence", choices=("legacy", "new"), default="new")
    ap.add_argument("--cap", default=None,
                    help="cap the feed coverage (e.g. 2026-12-12 for the stale feed)")
    ap.add_argument("--doc", default=str(ROOT / "data/reference/phils/deliveries.json"))
    args = ap.parse_args()

    doc = json.loads(Path(args.doc).read_text())
    ev = legacy_evidence if args.evidence == "legacy" else new_evidence
    today = datetime.now(timezone.utc).date()
    full = feed(doc, today, ev, cap=args.cap)
    d0 = date.fromisoformat(args.start)
    d1 = date.fromisoformat(args.end)
    dates = [str(d0 + i * DAY) for i in range((d1 - d0).days + 1)]
    records, coverage = backtest.walk(full, dates)
    active = sum(c["active"] for c in coverage)
    supported = sum(c["supported"] for c in coverage)
    out = dict(
        evidence=args.evidence, cap=args.cap, dates=len(coverage),
        feed_aircraft=len(full["aircraft"]),
        with_hex=sum(1 for r in full["aircraft"] if r.get("hex")),
        active_aircraft_days=active, supported_aircraft_days=supported,
        coverage=round(supported / active, 4) if active else None,
        summary=backtest.summary(records),
    )
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
