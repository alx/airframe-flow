#!/usr/bin/env python3
"""Prediction validation v2 for the Radar daily survival forecast.

Publication-time-aware walk-forward: an issue dated T sees only events dated
<= T-1 whose trade-press post was published before T. Reports Brier skill
scores against naive and historical-cohort baselines, calibration curves,
confidence intervals, unique-aircraft counts, breakdowns by programme and
assembly site, and identification corroboration rate by matching method.
"""
from __future__ import annotations

import argparse
import json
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


def daily_frame(code, data, store):
    folder = model._daily_folder(code, data, store)
    return folder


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
        folder = daily_frame(code, data, store)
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
    ap.add_argument("--from", dest="start", default="2026-11-15")
    ap.add_argument("--to", dest="end", default="2026-12-26")
    ap.add_argument("--doc", default=str(ROOT / "data/reference/phils/deliveries.json"))
    ap.add_argument("--plain", action="store_true",
                    help="also report the non-publication-aware walk for comparison")
    args = ap.parse_args()

    doc = json.loads(Path(args.doc).read_text())
    today = datetime.now(timezone.utc).date()
    feed = radar_backtest.feed(doc, today, radar_backtest.new_evidence)
    d0, d1 = date.fromisoformat(args.start), date.fromisoformat(args.end)
    dates = [str(d0 + i * DAY) for i in range((d1 - d0).days + 1)]
    records, coverage = backtest.walk(feed, dates, publication=True)
    out = dict(
        walk=dict(dates=len(coverage), feed_aircraft=len(feed["aircraft"]),
                  with_hex=sum(1 for r in feed["aircraft"] if r.get("hex")),
                  records=len(records),
                  unique_aircraft=validate.unique_aircraft(records),
                  active_aircraft_days=sum(c["active"] for c in coverage),
                  supported_aircraft_days=sum(c["supported"] for c in coverage)),
        skill=validate.skill(records),
        calibration=validate.calibration(records),
        by_programme=validate.breakdown(records, "programme"),
        by_site=validate.breakdown(records, "airport"),
        identification=identification(feed, doc, ROOT / "data", ROOT / "data" / "assembly"),
    )
    if args.plain:
        plain, _ = backtest.walk(feed, dates, publication=False)
        out["plain_walk"] = dict(records=len(plain),
                                 unique_aircraft=validate.unique_aircraft(plain))
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
