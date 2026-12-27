#!/usr/bin/env python3
"""Publication-aware 7/14/30/60-day backtest: trade-press reference vs expanded.

Before: the verified trade-press reference (phils, Sep-Dec).
After: the expanded reference from the inferred lifecycle events (full 2026
local adsb.lol daily tiers) plus the verified trade-press events.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, timedelta, timezone
from typing import cast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/processing"))
sys.path.insert(0, str(ROOT))

import radar_backtest  # noqa: E402
from radar import backtest, engine, validate  # noqa: E402

DAY = timedelta(days=1)
HORIZONS = ("7", "14", "30", "60")
EVENTS = ROOT / "data" / "assembly" / "lifecycle" / "inferred_events.json"
PHILS = ROOT / "data" / "reference" / "phils" / "deliveries.json"


def expanded_feed(events, today) -> dict | None:
    """Radar feed rows from inferred first flights and delivery candidates."""
    first = {}
    delivered = {}
    for e in events:
        if e["kind"] == "first_flight":
            first.setdefault(e["icao"], e)
        elif e["kind"] == "delivery_candidate":
            delivered.setdefault(e["icao"], e["date"])
    dates = [e["date"] for e in first.values()]
    if not dates:
        return None
    start, end = min(dates), max(dates)
    rows = []
    for icao, e in first.items():
        if not e.get("programme") or not e.get("maker"):
            continue
        row = dict(id=f"{e['maker']}|{e['programme']}|{icao}", airport=e["site"],
                   maker=e["maker"], programme=e["programme"], msn=icao,
                   through=str(end), vintage=str(today),
                   coverage_start=str(start), first=e["date"], hex=icao)
        d = delivered.get(icao)
        if d and d >= e["date"]:
            row["delivered"] = d
        rows.append(row)
    return dict(issued=str(today), aircraft=rows)


def run(feed, start, end, publication=True, label="walk", progress_every=20) -> dict:
    d0, d1 = date.fromisoformat(start), date.fromisoformat(end)
    dates = [str(d0 + i * DAY) for i in range((d1 - d0).days + 1)]
    records = []
    coverage = []
    for i, issued in enumerate(dates):
        truncated = backtest.truncate(feed, issued, publication=publication)
        if not truncated:
            continue
        snap = engine.analyse(truncated)
        aircraft = cast(dict, snap["aircraft"])
        active = [r for r in aircraft.values() if not r.get("delivered")]
        supported = sum(1 for r in active if r.get("probabilities"))
        coverage.append(dict(issued=issued, active=len(active), supported=supported))
        records += backtest.evaluate(snap, feed, issued)
        if progress_every and (i + 1) % progress_every == 0:
            print(f"progress {label}: {i + 1}/{len(dates)} dates, "
                  f"{len(records)} records", file=sys.stderr, flush=True)
    active = sum(c["active"] for c in coverage)
    supported = sum(c["supported"] for c in coverage)
    return dict(
        dates=len(coverage), records=len(records),
        unique_aircraft=validate.unique_aircraft(records),
        active_aircraft_days=active, supported_aircraft_days=supported,
        coverage=round(supported / active, 4) if active else None,
        skill=validate.skill(records, bootstrap_n=100),
    )


def phils_range(doc):
    froms = [r["date"] for r in doc.get("first_flights", [])]
    return min(froms), max(froms)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--events", default=str(EVENTS))
    ap.add_argument("--phils", default=str(PHILS))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    today = datetime.now(timezone.utc).date()
    try:
        phils = json.loads(Path(args.phils).read_text())
        events = json.loads(Path(args.events).read_text())["events"]
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    # before: verified trade-press reference only
    before_feed = radar_backtest.feed(phils, today, radar_backtest.new_evidence)
    start, end = phils_range(phils)
    before = run(before_feed, start, end, label="before")
    before["reference_first_flights"] = len(phils.get("first_flights", []))
    before["reference_deliveries"] = len(phils.get("deliveries", []))

    # after: expanded reference from inferred lifecycle events
    after_feed = expanded_feed(events, today)
    if after_feed is None:
        print("error: no inferred first flights", file=sys.stderr)
        return 1
    after = run(after_feed, min(r["first"] for r in after_feed["aircraft"]),
                max(r["through"] for r in after_feed["aircraft"]), label="after")
    after["reference_first_flights"] = len(after_feed["aircraft"])
    after["reference_deliveries"] = sum(1 for r in after_feed["aircraft"] if r.get("delivered"))

    out: dict = dict(
        generated_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        before=before, after=after)
    if args.json:
        print(json.dumps(out, indent=1))
    else:
        for name in ("before", "after"):
            d = out[name]
            print(f"{name}: dates={d['dates']} records={d['records']} "
                  f"aircraft={d['unique_aircraft']} coverage={d['coverage']} "
                  f"reference_first_flights={d['reference_first_flights']}")
            for s in d["skill"]:
                if s.get("n"):
                    print(f"   {s['days']}d n={s['n']} ac={s['aircraft']} "
                          f"brier={s['brier']} bss_naive={s['bss_naive']}")
                else:
                    print(f"   {s['days']}d n=0 model_only={s.get('model_n')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
