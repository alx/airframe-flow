#!/usr/bin/env python3
"""Publication-aware 7/14/30/60-day backtests.

Two separate measurements:
  verified                 - the independently verified trade-press reference
                             (phils, Sep-Dec); the reported accuracy metric.
  inferred_label_experiment - the expanded reference from inferred lifecycle
                             events (full 2026 local adsb.lol daily tiers).
                             Outcomes are inferred, so this is an experiment,
                             not independently verified forecast accuracy.

Inferred outcomes: a positive needs a verified factory-origin delivery on or
before the cutoff; a negative is only counted when the aircraft was still
observed at or after the cutoff (aircraft-specific observation coverage).
Missing delivery evidence is unknown, never negative.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import cast

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/processing"))
sys.path.insert(0, str(ROOT))

import lifecycle  # noqa: E402
import radar_backtest  # noqa: E402
from radar import backtest, engine, validate  # noqa: E402

DAY = timedelta(days=1)
EVENTS = ROOT / "data" / "assembly" / "lifecycle" / "inferred_events.json"
LIFECYCLES = ROOT / "data" / "assembly" / "lifecycle" / "lifecycles.json"
PHILS = ROOT / "data" / "reference" / "phils" / "deliveries.json"
COVERAGE = ROOT / "data" / "assembly" / "lifecycle" / "observation_coverage.json"


def expanded_feed(events, identities, today) -> dict | None:
    """Radar feed rows from inferred first flights (with observation coverage)."""
    first = {}
    delivered = {}
    for e in events:
        if e["kind"] == "first_flight":
            first.setdefault(e["identity"], e)
        elif e["kind"] == "delivery_candidate":
            delivered.setdefault(e["identity"], e["date"])
    dates = [e["date"] for e in first.values()]
    if not dates:
        return None
    start = min(dates)
    lasts = [i.get("last") for i in identities.values() if i.get("last")]
    cov_end = max(lasts) if lasts else max(dates)   # dataset observation coverage
    rows = []
    for key, e in first.items():
        if not e.get("programme") or not e.get("maker"):
            continue
        ident = identities.get(key) or {}
        row = dict(id=f"{e['maker']}|{e['programme']}|{key}", airport=e["site"],
                   maker=e["maker"], programme=e["programme"], msn=key,
                   through=str(cov_end), vintage=str(today),
                   coverage_start=str(start), first=e["date"], hex=e["icao"],
                   observed_until=ident.get("last"))
        d = delivered.get(key)
        if d and d >= e["date"]:
            row["delivered"] = d
        rows.append(row)
    return dict(issued=str(today), aircraft=rows)


def evaluate_inferred(snap, feed, issued) -> list[dict]:
    """Outcome rules for the inferred-label experiment.

    The observation window is [issued, cutoff]. An outcome is known only when
    the dataset covers the full forecast horizon (its observation coverage
    reaches the cutoff) and the aircraft was observed through the end of that
    window - the delivery date for a positive outcome, the cutoff for a
    negative outcome. The same completeness requirement applies to both
    outcomes; missing delivery evidence without coverage is unknown, never
    negative.
    """
    issued_d = date.fromisoformat(issued)
    rows = {r["id"]: r for r in feed["aircraft"]}
    cov_end = max((date.fromisoformat(r["through"]) for r in feed["aircraft"]
                   if r.get("through")), default=None)
    records = []
    for uid, r in snap["aircraft"].items():
        f = rows.get(uid) or {}
        delivered = date.fromisoformat(f["delivered"]) if f.get("delivered") else None
        observed_until = (date.fromisoformat(f["observed_until"])
                          if f.get("observed_until") else None)
        through = date.fromisoformat(r["through"]) if r.get("through") else issued_d - DAY
        if delivered is not None and delivered <= through:
            continue   # delivered before the forecast data cutoff
        for h, p in r.get("probabilities", {}).items():
            cutoff = issued_d + int(h) * DAY
            if cov_end is None or cov_end < cutoff:
                continue   # dataset coverage does not reach the full horizon
            positive = delivered is not None and delivered <= cutoff
            window_end = delivered if positive else cutoff
            if observed_until is None or window_end is None or observed_until < window_end:
                continue   # incomplete observation window for either outcome
            records.append(dict(issued=str(issued), id=uid, days=int(h), p=p,
                                y=1 if positive else 0,
                                airport=r.get("airport"), programme=r.get("programme"),
                                maker=r.get("maker")))
    return records


def _skill(records, bootstrap_n=100):
    return validate.skill(records, bootstrap_n=bootstrap_n)


def run_verified(feed, start, end, label="verified", progress_every=20) -> dict:
    """Independently verified reference: the standard publication-aware walk."""
    d0, d1 = date.fromisoformat(start), date.fromisoformat(end)
    dates = [str(d0 + i * DAY) for i in range((d1 - d0).days + 1)]
    records, coverage = backtest.walk(feed, dates, publication=True)
    active = sum(c["active"] for c in coverage)
    supported = sum(c["supported"] for c in coverage)
    return dict(
        dates=len(coverage), records=len(records),
        unique_aircraft=validate.unique_aircraft(records),
        active_aircraft_days=active, supported_aircraft_days=supported,
        coverage=round(supported / active, 4) if active else None,
        skill=_skill(records),
    )


def run_inferred(feed, start, end, coverage=None, label="inferred_label_experiment",
                 progress_every=20) -> dict:
    """Inferred-label experiment with unknown outcomes and observation coverage.

    When observation coverage is given, records are restricted to sites whose
    per-site/per-day observation coverage reaches MIN_SITE_COVERAGE over the
    experiment window; the coverage of every site is reported.
    """
    d0, d1 = date.fromisoformat(start), date.fromisoformat(end)
    dates = [str(d0 + i * DAY) for i in range((d1 - d0).days + 1)]
    records = []
    cov = []
    for i, issued in enumerate(dates):
        truncated = backtest.truncate(feed, issued, publication=True)
        if not truncated:
            continue
        snap = engine.analyse(truncated)
        aircraft = cast(dict, snap["aircraft"])
        active = [r for r in aircraft.values() if not r.get("delivered")]
        supported = sum(1 for r in active if r.get("probabilities"))
        cov.append(dict(issued=issued, active=len(active), supported=supported))
        records += evaluate_inferred(snap, feed, issued)
        if progress_every and (i + 1) % progress_every == 0:
            print(f"progress {label}: {i + 1}/{len(dates)} dates, "
                  f"{len(records)} records", file=sys.stderr, flush=True)
    active = sum(c["active"] for c in cov)
    supported = sum(c["supported"] for c in cov)
    out: dict = dict(
        dates=len(cov), records=len(records),
        unique_aircraft=validate.unique_aircraft(records),
        active_aircraft_days=active, supported_aircraft_days=supported,
        coverage=round(supported / active, 4) if active else None,
        skill=_skill(records),
    )
    if coverage:
        site_cov = lifecycle.coverage_for_window(coverage, start, end)
        comparable = set(lifecycle.comparable_sites(site_cov))
        before = len(records)
        records = [r for r in records if r.get("airport") in comparable]
        out["site_coverage"] = {
            k: {kk: vv for kk, vv in v.items() if kk != "dates"}
            for k, v in site_cov.items()}
        out["comparable_sites"] = sorted(comparable)
        out["excluded_sites"] = sorted(set(site_cov) - comparable)
        out["min_site_coverage"] = lifecycle.MIN_SITE_COVERAGE
        out["records_before_coverage_filter"] = before
        out["records"] = len(records)
        out["unique_aircraft"] = validate.unique_aircraft(records)
        out["skill"] = _skill(records)
    return out


def phils_range(doc):
    froms = [r["date"] for r in doc.get("first_flights", [])]
    return min(froms), max(froms)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--events", default=str(EVENTS))
    ap.add_argument("--lifecycles", default=str(LIFECYCLES))
    ap.add_argument("--phils", default=str(PHILS))
    ap.add_argument("--coverage", default=str(COVERAGE))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    today = datetime.now(timezone.utc).date()
    try:
        phils = json.loads(Path(args.phils).read_text())
        events = json.loads(Path(args.events).read_text())["events"]
        identities = json.loads(Path(args.lifecycles).read_text())["lifecycles"]
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    try:
        coverage = json.loads(Path(args.coverage).read_text())
    except (OSError, ValueError):
        coverage = None

    # independently verified reference (trade press, Sep-Dec)
    before_feed = radar_backtest.feed(phils, today, radar_backtest.new_evidence)
    start, end = phils_range(phils)
    verified = run_verified(before_feed, start, end)
    verified["reference_first_flights"] = len(phils.get("first_flights", []))
    verified["reference_deliveries"] = len(phils.get("deliveries", []))

    # inferred-label experiment (expanded reference, full year)
    after_feed = expanded_feed(events, identities, today)
    if after_feed is None:
        print("error: no inferred first flights", file=sys.stderr)
        return 1
    experiment = run_inferred(after_feed, min(r["first"] for r in after_feed["aircraft"]),
                              max(r["through"] for r in after_feed["aircraft"]),
                              coverage=coverage)
    experiment["reference_first_flights"] = len(after_feed["aircraft"])
    experiment["reference_deliveries"] = sum(1 for r in after_feed["aircraft"]
                                             if r.get("delivered"))

    out: dict = dict(
        generated_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        verified=verified, inferred_label_experiment=experiment)
    if args.json:
        print(json.dumps(out, indent=1))
    else:
        for name in ("verified", "inferred_label_experiment"):
            d = out[name]
            print(f"{name}: dates={d['dates']} records={d['records']} "
                  f"aircraft={d['unique_aircraft']} coverage={d['coverage']} "
                  f"reference_first_flights={d['reference_first_flights']} "
                  f"reference_deliveries={d['reference_deliveries']}")
            if d.get("comparable_sites"):
                print(f"   comparable_sites={','.join(d['comparable_sites'])} "
                      f"excluded_sites={','.join(d.get('excluded_sites') or [])} "
                      f"records_before_coverage_filter={d.get('records_before_coverage_filter')}")
            for s in d["skill"]:
                if s.get("n"):
                    print(f"   {s['days']}d n={s['n']} ac={s['aircraft']} "
                          f"brier={s['brier']} bss_naive={s['bss_naive']}")
                else:
                    print(f"   {s['days']}d n=0 model_only={s.get('model_n')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
