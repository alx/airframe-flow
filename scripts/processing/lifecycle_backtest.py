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


def evaluate_inferred(snap, feed, issued, coverage=None) -> list[dict]:
    """Outcome rules for the inferred-label experiment.

    For every issue date and horizon the originating airport's own observation
    coverage must reach the forecast cutoff with sufficient density inside the
    forecast window [issued, cutoff]; another airport's coverage never extends
    eligibility. The aircraft must also be observed through the end of that
    window - the delivery date for a positive outcome, the cutoff for a
    negative outcome. Missing delivery evidence without coverage is unknown,
    never negative. Without a coverage document no outcome is scored.
    """
    if not coverage:
        return []   # ungated accuracy is never reported
    issued_d = date.fromisoformat(issued)
    issued_s = str(issued)
    rows = {r["id"]: r for r in feed["aircraft"]}
    eligible: dict[tuple, bool] = {}

    def window_ok(airport, h):
        key = (airport, h)
        if key not in eligible:
            cutoff = issued_d + int(h) * DAY
            eligible[key] = lifecycle.airport_window_eligible(
                coverage, airport, issued_s, str(cutoff))
        return eligible[key]

    records = []
    for uid, r in snap["aircraft"].items():
        f = rows.get(uid) or {}
        delivered = date.fromisoformat(f["delivered"]) if f.get("delivered") else None
        observed_until = (date.fromisoformat(f["observed_until"])
                          if f.get("observed_until") else None)
        through = date.fromisoformat(r["through"]) if r.get("through") else issued_d - DAY
        if delivered is not None and delivered <= through:
            continue   # delivered before the forecast data cutoff
        airport = r.get("airport")
        for h, p in r.get("probabilities", {}).items():
            cutoff = issued_d + int(h) * DAY
            if not window_ok(airport, h):
                continue   # airport-specific observation maturity not met
            positive = delivered is not None and delivered <= cutoff
            window_end = delivered if positive else cutoff
            if observed_until is None or window_end is None or observed_until < window_end:
                continue   # incomplete observation window for either outcome
            records.append(dict(issued=str(issued), id=uid, days=int(h), p=p,
                                y=1 if positive else 0,
                                airport=r.get("airport"), programme=r.get("programme"),
                                maker=r.get("maker")))
    return records


def load_coverage(path) -> tuple[dict | None, str]:
    """Load the observation coverage document, flagging missing or invalid docs."""
    try:
        doc = json.loads(Path(path).read_text())
    except FileNotFoundError:
        return None, "missing"
    except (OSError, ValueError):
        return None, "invalid"
    if not isinstance(doc, dict) or not isinstance(doc.get("sites"), dict) \
            or not doc["sites"]:
        return None, "invalid"
    for st in doc["sites"].values():
        if not isinstance(st, dict) or not isinstance(st.get("dates"), list) \
                or not st["dates"]:
            return None, "invalid"
    return doc, "ok"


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
    """Inferred-label experiment with unknown outcomes and airport observation coverage.

    Records are restricted to sites whose observation coverage reaches
    MIN_SITE_COVERAGE over the experiment window and, per issue date and
    horizon, to the originating airport's own coverage through the cutoff with
    sufficient density inside the forecast window. Active aircraft-days,
    supported aircraft-days, coverage and skill are all computed on the
    filtered set. Without a coverage document the accuracy metrics are
    withheld (ungated).
    """
    d0, d1 = date.fromisoformat(start), date.fromisoformat(end)
    dates = [str(d0 + i * DAY) for i in range((d1 - d0).days + 1)]
    gated = bool(coverage)
    site_cov = lifecycle.coverage_for_window(coverage, start, end) if gated else {}
    comparable = set(lifecycle.comparable_sites(site_cov)) if gated else None
    records: list[dict] = []
    raw_records = 0
    cov = []
    for i, issued in enumerate(dates):
        truncated = backtest.truncate(feed, issued, publication=True)
        if not truncated:
            continue
        snap = engine.analyse(truncated)
        aircraft = cast(dict, snap["aircraft"])
        if comparable is not None:
            aircraft = {k: r for k, r in aircraft.items()
                        if r.get("airport") in comparable}
        active = [r for r in aircraft.values() if not r.get("delivered")]
        supported = sum(1 for r in active if r.get("probabilities"))
        cov.append(dict(issued=issued, active=len(active), supported=supported))
        if gated:
            recs = evaluate_inferred(snap, feed, issued, coverage)
            raw_records += len(recs)
            if comparable is not None:
                recs = [r for r in recs if r.get("airport") in comparable]
            records += recs
        if progress_every and (i + 1) % progress_every == 0:
            print(f"progress {label}: {i + 1}/{len(dates)} dates, "
                  f"{len(records)} records", file=sys.stderr, flush=True)
    active_days = sum(c["active"] for c in cov)
    supported_days = sum(c["supported"] for c in cov)
    out: dict = dict(
        gated=gated,
        dates=len(cov), records=len(records),
        unique_aircraft=validate.unique_aircraft(records),
        active_aircraft_days=active_days, supported_aircraft_days=supported_days,
        coverage=round(supported_days / active_days, 4) if active_days else None,
        skill=_skill(records) if gated else None,
    )
    if gated:
        out["site_coverage"] = {
            k: {kk: vv for kk, vv in v.items() if kk != "dates"}
            for k, v in site_cov.items()}
        out["comparable_sites"] = sorted(comparable or [])
        out["excluded_sites"] = sorted(set(site_cov) - (comparable or set()))
        out["min_site_coverage"] = lifecycle.MIN_SITE_COVERAGE
        out["records_before_coverage_filter"] = raw_records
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
    coverage, coverage_status = load_coverage(args.coverage)
    if coverage_status != "ok":
        print(f"warning: observation coverage {coverage_status} ({args.coverage}); "
              "inferred accuracy metrics withheld (ungated)", file=sys.stderr)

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

    experiment["coverage_status"] = coverage_status
    out: dict = dict(
        generated_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        coverage_status=coverage_status,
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
            for s in d.get("skill") or []:
                if s.get("n"):
                    print(f"   {s['days']}d n={s['n']} ac={s['aircraft']} "
                          f"brier={s['brier']} bss_naive={s['bss_naive']}")
                else:
                    print(f"   {s['days']}d n=0 model_only={s.get('model_n')}")
    return 0 if coverage_status == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
