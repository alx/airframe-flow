"""Walk-forward backtest of the daily survival forecast, without look-ahead.

An issue dated ``issued`` sees only reference events dated on or before its
coverage end (``issued - 1 day``) and only ADS-B evidence for those dates.
The reported outcome is read from the full feed afterwards and is used for
scoring only; a forecast whose outcome is not yet observable is skipped.
"""

from datetime import date, timedelta

from . import engine

DAY = timedelta(days=1)


def _d(s):
    return date.fromisoformat(s)


def truncate(doc, issued):
    """The feed as it could have been issued on ``issued`` (no look-ahead)."""
    issued = _d(issued)
    latest = max(_d(r["through"]) for r in doc["aircraft"])
    through = min(issued - DAY, latest)
    rows = []
    for r in doc["aircraft"]:
        if _d(r["first"]) > through:
            continue
        row = {k: v for k, v in r.items() if k not in ("delivered", "delivered_source")}
        d = r.get("delivered")
        if d and _d(d) <= through:
            row["delivered"] = d
            if r.get("delivered_source"):
                row["delivered_source"] = r["delivered_source"]
        row["through"] = str(through)
        row["vintage"] = str(issued)
        rows.append(row)
    if not rows:
        return None
    return dict(issued=str(issued), aircraft=rows)


def evaluate(snap, full, issued):
    """Score one issue's supported forecasts against the reported outcomes."""
    issued = _d(issued)
    coverage_to = max(_d(r["through"]) for r in full["aircraft"])
    delivered = {r["id"]: _d(r["delivered"]) for r in full["aircraft"] if r.get("delivered")}
    records = []
    for uid, r in snap["aircraft"].items():
        for h, p in r.get("probabilities", {}).items():
            cutoff = issued + int(h) * DAY
            d = delivered.get(uid)
            if d is not None and d <= cutoff:
                y = 1
            elif coverage_to >= cutoff:
                y = 0
            else:
                continue  # outcome not observable yet
            records.append(dict(issued=str(issued), id=uid, days=int(h), p=p, y=y))
    return records


def walk(doc, dates, run=engine.analyse):
    """Run the truncated feed for each issue date and score its forecasts."""
    records = []
    coverage = []
    for issued in dates:
        truncated = truncate(doc, issued)
        if not truncated:
            continue
        snap = run(truncated)
        active = [r for r in snap["aircraft"].values() if not r.get("delivered")]
        supported = sum(1 for r in active if r.get("probabilities"))
        coverage.append(dict(issued=str(issued), active=len(active), supported=supported))
        records += evaluate(snap, doc, issued)
    return records, coverage


def summary(records, horizons=engine.HORIZONS):
    out = []
    for h in horizons:
        s = [(r["p"], r["y"]) for r in records if r["days"] == h]
        n = len(s)
        out.append(dict(
            days=h, n=n,
            mean_prediction=round(sum(p for p, _ in s) / n, 3) if n else None,
            reported_rate=round(sum(y for _, y in s) / n, 3) if n else None,
            brier=round(sum((p - y) ** 2 for p, y in s) / n, 4) if n else None,
        ))
    return out
