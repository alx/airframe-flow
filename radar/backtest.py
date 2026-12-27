"""Walk-forward backtest of the daily survival forecast, without look-ahead.

An issue dated ``issued`` sees only reference events dated on or before its
coverage end (``issued - 1 day``) and only ADS-B evidence for those dates.
The reported outcome is read from the full feed afterwards and is used for
scoring only; a forecast whose outcome is not yet observable is skipped.
"""

import re
from datetime import date, timedelta

from . import engine

DAY = timedelta(days=1)
_POST_DATE = re.compile(r"/(\d{4})/(\d{2})/(\d{2})/")


def _d(s):
    return date.fromisoformat(s)


def pub_date(url):
    """Publication date of a source URL (the trade-press post day), or None."""
    m = _POST_DATE.search(url or "")
    return date(int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def truncate(doc, issued, publication=False) -> dict | None:
    """The feed as it could have been issued on ``issued`` (no look-ahead).

    With ``publication=True`` an event is also only visible once the post that
    reported it was published: a source URL dated on or after the issue day is
    still unknown to an issue made that day.
    """
    issued = _d(issued)
    latest = max(_d(r["through"]) for r in doc["aircraft"])
    through = min(issued - DAY, latest)
    rows = []
    for r in doc["aircraft"]:
        first = r.get("first")
        if first and _d(first) > through:
            continue
        if publication and first:
            pub = pub_date(r.get("first_source"))
            if pub and pub >= issued:
                continue
        row = {k: v for k, v in r.items() if k not in ("delivered", "delivered_source")}
        d = r.get("delivered")
        if d and _d(d) <= through:
            if publication:
                pub = pub_date(r.get("delivered_source"))
                if pub and pub >= issued:
                    d = None
            if d:
                row["delivered"] = d
                if r.get("delivered_source"):
                    row["delivered_source"] = r["delivered_source"]
        row["through"] = str(through)
        row["vintage"] = str(issued)
        rows.append(row)
    if not rows:
        return None
    return dict(issued=str(issued), aircraft=rows)


def evaluate(snap, full, issued) -> list[dict]:
    """Score one issue's supported forecasts against reported outcomes.

    A record is scored only when its observation window is complete: the
    reference feed must cover the whole [issued, cutoff] span, for positive
    and negative outcomes alike (no right-censoring asymmetry). A delivery
    dated on or before the issue's data cutoff is excluded: the aircraft was
    already delivered before the forecast window opened.
    """
    issued = _d(issued)
    coverage_to = max(_d(r["through"]) for r in full["aircraft"])
    full_rows = {r["id"]: r for r in full["aircraft"]}
    records = []
    for uid, r in snap["aircraft"].items():
        through = _d(r["through"]) if r.get("through") else issued - DAY
        f = full_rows.get(uid) or {}
        d = _d(f["delivered"]) if f.get("delivered") else None
        if d is not None and d <= through:
            continue  # delivered before the forecast data cutoff
        dpub = pub_date(f.get("delivered_source"))
        for h, p in r.get("probabilities", {}).items():
            cutoff = issued + int(h) * DAY
            if coverage_to < cutoff:
                continue  # observation window not complete
            y = 1 if (d is not None and d <= cutoff) else 0
            records.append(dict(
                issued=str(issued), id=uid, days=int(h), p=p, y=y,
                airport=r.get("airport"), programme=r.get("programme"),
                maker=r.get("maker"), through=str(through),
                delivered=str(d) if d else None,
                delivered_pub=str(dpub) if dpub else None))
    return records


def walk(doc, dates, run=engine.analyse, publication=False) -> tuple[list[dict], list[dict]]:
    """Run the truncated feed for each issue date and score its forecasts."""
    records = []
    coverage = []
    for issued in dates:
        truncated = truncate(doc, issued, publication=publication)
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
