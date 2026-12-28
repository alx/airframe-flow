#!/usr/bin/env python3
"""Prediction validation v2 for the Radar daily survival forecast.

Publication-time-aware walk-forward: an issue dated T sees only events dated
<= T-1 whose trade-press post was published before T. Reports Brier skill
scores against naive and historical-cohort baselines, calibration curves,
confidence intervals, unique-aircraft counts, breakdowns by programme and
assembly site, and identification corroboration rate by matching method.

Walk dates come from the reference feed's own coverage, not constants.
--mode weekly walks the full coverage and rebuilds the accumulated state of
matured forecasts; --mode daily is genuinely incremental: it walks only the
issue dates whose forecasts matured since the previous coverage and merges
their records into the state (all four horizons 7/14/30/60). --mode auto
picks weekly when the last full run is older than seven days.

Reports are private timestamped JSON under the validation directory with one
compact trend line per run. A coverage or calibration regression exits 1 so
the caller can alert without blocking publication; insufficient history is
reported as such and never treated as a regression.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/processing"))
sys.path.insert(0, str(ROOT))

import aircraft_probability as model  # noqa: E402
import polars as pl  # noqa: E402
import radar_backtest  # noqa: E402
from radar import backtest, validate  # noqa: E402

DAY = timedelta(days=1)
WEEKLY_EVERY_DAYS = 7    # a full walk runs when the last one is older
HORIZONS = ("7", "14", "30", "60")
COVERAGE_DROP = 0.05     # absolute coverage drop that counts as a regression
CALIBRATION_WORSEN = 0.10  # calibration gap worsening that counts as a regression
MIN_SAMPLE = 20          # records needed before a horizon can be compared


def default_report_dir():
    """Private validation directory beside the Radar feed/archive."""
    explicit = os.environ.get("RADAR_VALIDATION_DIR")
    if explicit:
        return Path(explicit)
    for name in ("RADAR_EXPORT", "RADAR_ARCHIVE"):
        value = os.environ.get(name)
        if value:
            return Path(value).parent / "validation"
    return None


def pick_mode(trends_path, today):
    """auto: weekly when there is no full run within the last seven days."""
    last = None
    if trends_path and trends_path.exists():
        for line in trends_path.read_text().splitlines():
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if entry.get("mode") == "weekly":
                last = entry.get("run_at")
    if not last:
        return "weekly"
    try:
        day = date.fromisoformat(last[:10])
    except ValueError:
        return "weekly"
    return "weekly" if (today - day).days >= WEEKLY_EVERY_DAYS else "daily"


def walk_dates(doc, today):
    """Full walk range from the reference coverage (no hardcoded dates)."""
    cov_from = date.fromisoformat(doc["coverage"]["from"])
    cov_to = date.fromisoformat(doc["coverage"]["to"])
    end = min(cov_to, today - DAY)
    start = cov_from
    if start > end:
        return [], start, end
    dates = [str(start + i * DAY) for i in range((end - start).days + 1)]
    return dates, start, end


def matured_dates(previous_coverage, coverage_to, horizons=HORIZONS):
    """Issue dates whose forecast at some horizon matured since the last coverage.

    A record at issue T and horizon h is scoreable once the feed covers
    T + h. When coverage advances from C0 to C1, the newly scoreable issue
    dates are T in (C0 - h, C1 - h] for each horizon h.
    """
    out = set()
    for h in horizons:
        step = timedelta(days=int(h))
        day = previous_coverage - step + DAY
        last = coverage_to - step
        while day <= last:
            out.add(day)
            day += DAY
    return sorted(out)


def daily_dates(previous_coverage, coverage_to, horizons=HORIZONS):
    """Issue dates to walk incrementally.

    Newly available issue dates (C0, C1] refresh the coverage statistics even
    before their forecasts mature; newly matured dates for each horizon add
    scored records to the state.
    """
    out = set(matured_dates(previous_coverage, coverage_to, horizons))
    day = previous_coverage + DAY
    while day <= coverage_to:
        out.add(day)
        day += DAY
    return sorted(out)


def load_state(path) -> dict | None:
    if path and path.exists():
        try:
            return json.loads(path.read_text())
        except (OSError, ValueError):
            return None
    return None


def save_state(path, state):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state))
    tmp.replace(path)


def merge_state(state, records, coverage) -> dict:
    """Merge newly matured records and per-date coverage into the state."""
    if state is None:
        state = dict(dates={}, records={})
    state = dict(state)
    for entry in coverage:
        state["dates"][entry["issued"]] = [entry["active"], entry["supported"]]
    for record in records:
        key = f"{record['issued']}|{record['id']}|{record['days']}"
        state["records"][key] = record
    return state


def merge_added(state, records, coverage):
    """Merge and report how many records were actually new (unique additions)."""
    before = len(state["records"]) if state else 0
    state = merge_state(state, records, coverage)
    return state, len(state["records"]) - before


def state_coverage(state):
    active = sum(v[0] for v in state["dates"].values())
    supported = sum(v[1] for v in state["dates"].values())
    return active, supported, (round(supported / active, 4) if active else None)


def last_entry(trends_path, mode):
    """Most recent trend entry for the same mode, or None."""
    if not trends_path or not trends_path.exists():
        return None
    last = None
    for line in trends_path.read_text().splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if entry.get("mode") == mode:
            last = entry
    return last


def regressions(report, previous):
    """Coverage and calibration regressions against the previous same-mode run."""
    out = []
    if not previous:
        return out
    cov = report["walk"].get("coverage")
    prev = previous.get("coverage")
    if cov is not None and prev is not None and cov < prev - COVERAGE_DROP:
        out.append(dict(kind="coverage", detail=f"coverage {prev:.3f} -> {cov:.3f}"))
    current = {str(s["days"]): s for s in report["skill"]}
    old = previous.get("horizons", {})
    for h in HORIZONS:
        c = current.get(h) or {}
        o = old.get(h) or {}
        if (o.get("n") or 0) >= MIN_SAMPLE and (c.get("n") or 0) == 0:
            out.append(dict(kind="sample", detail=f"{h}d: n {o.get('n')} -> 0"))
            continue
        if (c.get("n") or 0) >= MIN_SAMPLE and (o.get("n") or 0) >= MIN_SAMPLE:
            if None in (c.get("mean_prediction"), c.get("reported_rate"),
                        o.get("mean_prediction"), o.get("reported_rate")):
                continue
            gap = abs(c["mean_prediction"] - c["reported_rate"])
            prev_gap = abs(o["mean_prediction"] - o["reported_rate"])
            if gap > prev_gap + CALIBRATION_WORSEN:
                out.append(dict(kind="calibration",
                                detail=f"{h}d: gap {prev_gap:.3f} -> {gap:.3f}"))
    return out


def assess(report, previous):
    """Classify the run: insufficient_history, ok, or regression.

    A previously established sample disappearing entirely (n >= MIN_SAMPLE
    before, n == 0 now) is a regression even when no comparable horizon
    remains. Otherwise insufficient history is never a regression.
    """
    if not previous:
        return "insufficient_history", []
    regs = regressions(report, previous)
    if regs:
        return "regression", regs
    current = {str(s["days"]): s for s in report["skill"]}
    old = previous.get("horizons") or {}
    comparable = any(
        (current.get(h) or {}).get("n", 0) >= MIN_SAMPLE
        and (old.get(h) or {}).get("n", 0) >= MIN_SAMPLE
        for h in HORIZONS)
    return ("ok" if comparable else "insufficient_history"), []


def trend_entry(report):
    """Compact line appended to trends.jsonl for historical accuracy trends."""
    return dict(
        run_at=report["run_at"], mode=report["mode"],
        start=report["dates"]["start"], end=report["dates"]["end"],
        status=report.get("status"),
        coverage=report["walk"].get("coverage"),
        records=report["walk"]["records"],
        unique_aircraft=report["walk"]["unique_aircraft"],
        new_records=report["walk"].get("new_records"),
        horizons={str(s["days"]): dict(
            n=s.get("n"), aircraft=s.get("aircraft"),
            mean_prediction=s.get("mean_prediction"),
            reported_rate=s.get("reported_rate"),
            brier=s.get("brier"), bss_naive=s.get("bss_naive"),
            bss_cohort=s.get("bss_cohort")) for s in report["skill"]},
        regressions=[r["kind"] for r in report["regressions"]],
    )


def summary_line(report):
    """Concise one-line metrics for the daily log."""
    w = report["walk"]
    parts = [f"mode={report['mode']}",
             f"status={report.get('status')}",
             f"dates={report['dates']['start']}..{report['dates']['end']}",
             f"records={w['records']}",
             f"aircraft={w['unique_aircraft']}",
             f"coverage={w['coverage']}",
             f"new={w.get('new_records')}"]
    for s in report["skill"]:
        d = s["days"]
        if s.get("n"):
            parts.append(f"{d}d:n={s['n']},ac={s['aircraft']},"
                         f"brier={s['brier']},bss_naive={s['bss_naive']}")
        else:
            parts.append(f"{d}d:n=0")
    parts.append(f"regressions={len(report['regressions'])}")
    return "validation " + " ".join(parts)


def identification(feed, doc, data, store):
    """Corroboration rate by matching method (not independent verification).

    A match is corroborated when a signal the method did not use agrees with
    the same hex: callsign-encoded serial or registration suffix for the
    audit's type match; the audit type match, callsign signal or programme
    type for a registration match; registration, type match or programme type
    for a callsign-serial match. Agreement between signals is corroboration,
    not independent proof of identity.
    """
    types = json.loads((ROOT / "config/assembly.json").read_text())["types"]
    first = {}
    for r in doc["first_flights"]:
        first.setdefault(r.get("msn"), r)
    stats = defaultdict(lambda: {"n": 0, "ok": 0})
    for r in feed["aircraft"]:
        hexid = r.get("hex")
        if not hexid:
            continue
        code, ds, msn, family = r["airport"], r["first"], str(r["msn"]), r["programme"]
        row = first.get(msn) or {}
        reg = row.get("test_registration") or row.get("registration")
        if reg and "*" in reg:
            reg = None
        folder = model._daily_folder(code, data, store)
        path = folder / f"{ds}.parquet"
        x = {}
        if path.exists():
            frame = pl.read_parquet(path)
            sub = frame.filter(pl.col("icao") == hexid)
            if sub.height:
                x = sub.row(0, named=True)
        reg_ok = bool(reg) and x.get("registration") == reg
        cs = x.get("callsign") or ""
        csn = bool(re.search(rf"(?:^|[^0-9]){re.escape(msn)}(?:[^0-9]|$)", cs))
        suffix = reg[-2:] if reg else ""
        csr = bool(suffix) and suffix in cs
        act = x.get("actype")
        act_ok = bool(act) and act in set(types.get(family, []))
        ck = store / "checks" / code / f"{ds}.json"
        tm = False
        if ck.exists():
            c = json.loads(ck.read_text())
            if not c.get("anomaly") and c.get("pod") == "prod":
                tm = any(m.get("hex") == hexid and m.get("programme") == family
                         for m in c.get("type_matches", []))
        if tm:
            method = "type_match"
            ok = csn or csr
        elif reg_ok:
            method = "registration"
            ok = tm or csn or csr or act_ok
        elif csn:
            method = "callsign_msn"
            ok = reg_ok or tm or act_ok or csr
        else:
            method = "other"
            ok = False
        stats[method]["n"] += 1
        stats[method]["ok"] += int(ok)
    out = []
    for name in ("type_match", "registration", "callsign_msn", "other"):
        s = stats.get(name)
        if not s:
            continue
        out.append(dict(method=name, n=s["n"], corroborated=s["ok"],
                        corroboration_rate=round(s["ok"] / s["n"], 3) if s["n"] else None,
                        ci=validate.wilson(s["ok"], s["n"])))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mode", choices=("auto", "daily", "weekly"), default="auto")
    ap.add_argument("--from", dest="start", default=None)
    ap.add_argument("--to", dest="end", default=None)
    ap.add_argument("--doc", default=str(ROOT / "data/reference/phils/deliveries.json"))
    ap.add_argument("--report", default=None,
                    help="private directory for timestamped JSON reports and trends")
    ap.add_argument("--json", action="store_true", help="print the full report JSON")
    ap.add_argument("--plain", action="store_true",
                    help="also report the non-publication-aware walk for comparison")
    args = ap.parse_args()

    doc = json.loads(Path(args.doc).read_text())
    today = datetime.now(timezone.utc).date()
    report_dir = Path(args.report) if args.report else default_report_dir()
    if report_dir is not None:
        resolved = report_dir.resolve()
        if resolved == ROOT.resolve() or ROOT.resolve() in resolved.parents:
            raise SystemExit("validation reports must live outside the publisher checkout")
    trends = (report_dir / "trends.jsonl") if report_dir else None
    state_path = (report_dir / "state.json") if report_dir else None
    mode = args.mode
    if mode == "auto":
        mode = pick_mode(trends, today) if trends else "weekly"

    feed = radar_backtest.feed(doc, today, radar_backtest.new_evidence)
    cov_to = min(date.fromisoformat(doc["coverage"]["to"]), today - DAY)
    state: dict | None = load_state(state_path) if state_path else None
    new_records = 0
    walked = dict(start=None, end=None, count=0)

    if args.start and args.end:
        # ad-hoc manual range: walk it directly, leave state and trends alone
        start, end = date.fromisoformat(args.start), date.fromisoformat(args.end)
        dates = [str(start + i * DAY) for i in range((end - start).days + 1)]
        records, coverage = backtest.walk(feed, dates, publication=True)
        state, new_records = merge_added(None, records, coverage)
        walked = dict(start=str(start), end=str(end), count=len(dates))
        mode = "manual"
    elif mode == "weekly" or state is None:
        if state is None:
            mode = "weekly"   # bootstrap: the first run always walks everything
        dates, start, end = walk_dates(doc, today)
        records, coverage = backtest.walk(feed, dates, publication=True)
        state, new_records = merge_added(None, records, coverage)
        walked = dict(start=str(start), end=str(end), count=len(dates))
    else:
        previous = date.fromisoformat(state["coverage"])
        new_dates = daily_dates(previous, cov_to)
        dates = [str(d) for d in new_dates]
        records, coverage = backtest.walk(feed, dates, publication=True)
        state, new_records = merge_added(state, records, coverage)
        walked = dict(start=dates[0] if dates else None,
                      end=dates[-1] if dates else None, count=len(dates))
    state["coverage"] = str(cov_to)
    state["updated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    recs = list(state["records"].values())
    active, supported, coverage = state_coverage(state)
    dates_sorted = sorted(state["dates"])
    walk = dict(
        dates=len(dates_sorted),
        feed_aircraft=len(feed["aircraft"]),
        with_hex=sum(1 for r in feed["aircraft"] if r.get("hex")),
        records=len(recs), unique_aircraft=validate.unique_aircraft(recs),
        active_aircraft_days=active, supported_aircraft_days=supported,
        coverage=coverage, new_records=new_records,
    )
    report = dict(
        run_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        mode=mode,
        dates=dict(start=dates_sorted[0] if dates_sorted else None,
                   end=dates_sorted[-1] if dates_sorted else None,
                   count=len(dates_sorted),
                   walked_start=walked["start"], walked_end=walked["end"],
                   walked_dates=walked["count"]),
        walk=walk,
        skill=validate.skill(recs),
        calibration=validate.calibration(recs),
        by_programme=validate.breakdown(recs, "programme"),
        by_site=validate.breakdown(recs, "airport"),
        identification=identification(feed, doc, ROOT / "data", ROOT / "data" / "assembly"),
    )
    if args.plain:
        plain, _ = backtest.walk(feed, dates, publication=False)
        report["plain_walk"] = dict(records=len(plain),
                                    unique_aircraft=validate.unique_aircraft(plain))
    status, regs = assess(report, last_entry(trends, mode))
    report["status"] = status
    report["regressions"] = regs

    manual = bool(args.start and args.end)
    if report_dir is not None:
        os.umask(0o077)
        report_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        if manual:
            # ad-hoc range: never touch the automated state or trends
            path = report_dir / f"manual-{stamp}.json"
        else:
            if state_path is not None:
                save_state(state_path, state)
            path = report_dir / f"report-{stamp}.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(report, indent=1))
        tmp.replace(path)
        if not manual:
            with (report_dir / "trends.jsonl").open("a") as fh:
                fh.write(json.dumps(trend_entry(report)) + "\n")
    if args.json:
        print(json.dumps(report, indent=1))
    else:
        print(summary_line(report))
        for r in report["regressions"]:
            print(f"validation regression: {r['kind']}: {r['detail']}")
    return 1 if status == "regression" else 0


if __name__ == "__main__":
    sys.exit(main())
