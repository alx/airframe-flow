"""Build aggregate Airbus views from the last completed private Radar run.

Never copy a feed, forecast record, identifier, or inferred outcome into Hugo.
The delayed edition cannot use current private snapshots.
"""
import json
import os
from math import fsum
from datetime import date, datetime, timezone
from pathlib import Path
import sys

from radar import engine, validate
from scripts.processing import siteconfig

MIN_AIRCRAFT = 10
MIN_RECORDS = 20


def read(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def observation(doc, code, today):
    row = doc.get("sites", {}).get(code)
    if not row:
        return None
    last = date.fromisoformat(row["last"])
    days, window = row["days"], row["window_days"]
    if last > today or not (type(days) is type(window) is int and 0 < days <= window):
        return None
    return dict(last=str(last), days=days, window=window)


def view(feed, state, today, code=None):
    """Report source-specific denominators. A missing probability is never zero."""
    def included(row):
        return row.get("maker") == "Airbus" and (not code or row.get("airport") == code)

    active = [r for r in feed.get("aircraft", {}).values()
              if included(r) and r.get("first") and not r.get("delivered")]
    issued = date.fromisoformat(feed["issued"]) if active else None
    if issued and not 0 <= (today - issued).days <= 3:
        issued, active = None, []

    through = date.fromisoformat(state["coverage"]) if state.get("coverage") else None
    records = [r for r in state.get("records", {}).values()
               if included(r) and through and through <= today
               and validate.available_date(r, r["days"]) <= through]
    if not active and not records:
        return {}
    # Use the same publication-aware naive baseline as validation, within scope.
    scored = validate.with_baselines(records)
    rows = []
    for h in engine.HORIZONS:
        probs = [r["probabilities"][str(h)] for r in active if str(h) in r["probabilities"]]
        sample = [r for r in scored if r["days"] == h and r.get("naive") is not None]
        count = len({r["id"] for r in sample})
        item = dict(days=h, supported=len(probs), n=len(sample), aircraft=count)
        if len(probs) >= MIN_AIRCRAFT:
            item["expected"] = int(fsum(probs) + 0.5)
        if count >= MIN_AIRCRAFT and len(sample) >= MIN_RECORDS:
            n = len(sample)
            model = validate.brier(sample)
            baseline = sum((r["naive"] - r["y"]) ** 2 for r in sample) / n
            item.update(predicted=round(100 * sum(r["p"] for r in sample) / n, 1),
                        reported=round(100 * sum(r["y"] for r in sample) / n, 1),
                        brier=round(model, 3))
            if baseline:
                item["skill"] = round(100 * (1 - model / baseline), 1)
        rows.append(item)
    return dict(issued=str(issued) if issued else None, active=len(active),
                through=str(through) if records else None, rows=rows,
                minimum=MIN_AIRCRAFT, min_records=MIN_RECORDS)


def build(tier):
    if tier != "subscriber":
        return {}, {}, {}
    feed, state = {}, {}
    export = os.getenv("RADAR_EXPORT")
    if export:
        source = Path(export)
        try:
            feed = engine.analyse(read(source))
        except (KeyError, TypeError, ValueError, AttributeError):
            print("Radar feed unavailable for display", file=sys.stderr)
        directory = Path(os.getenv("RADAR_VALIDATION_DIR") or source.parent / "validation")
        state = read(directory / "state.json")
    coverage = read(siteconfig.ROOT / "data/assembly/lifecycle/observation_coverage.json")
    return feed, state, coverage


def main(tier):
    today = datetime.now(timezone.utc).date()
    feed, state, coverage = build(tier)
    targets = {siteconfig.ROOT / "data/sites/portal/hugo-data": None}
    for sid in siteconfig.site_ids():
        site = siteconfig.load_site(sid)
        targets[site.hugo_data] = site.icao
    for folder, code in targets.items():
        dest = folder / "prediction.json"
        dest.unlink(missing_ok=True)
        if tier != "subscriber":
            continue
        try:
            data = view(feed, state, today, code)
            if code and (obs := observation(coverage, code, today)):
                data["observation"] = obs
            encoded = json.dumps(data, allow_nan=False)
        except (KeyError, TypeError, ValueError, AttributeError, ArithmeticError):
            print(f"Skipping invalid prediction inputs for {code or 'portal'}", file=sys.stderr)
            continue
        if data:
            folder.mkdir(parents=True, exist_ok=True)
            dest.write_text(encoded)


if __name__ == "__main__":
    main(sys.argv[1])
