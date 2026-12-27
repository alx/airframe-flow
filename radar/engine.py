"""Reported delivery model and point-in-time evaluation. Never infer delivery from silence."""

import csv
import io
import json
import math
from collections import defaultdict
from datetime import date, timedelta
from statistics import mean, median

DAY = date.fromisoformat
HORIZONS = (7, 14, 30, 60)


def group(r):
    return r["airport"], r["maker"], r["programme"], r["coverage_start"], r["through"]


def duration(r):
    return (DAY(r["delivered"]) - DAY(r["first"])).days


def forecast(r, cohort, issued):
    """Conditional survival at observed age. Each day uses only peers with follow-up."""
    through = DAY(r["through"])
    lag = (issued - through).days
    if not r.get("hex") or lag > 3:
        return (
            "missing unique ADS-B match"
            if not r.get("hex")
            else "reporting lag exceeds 3 days"
        )
    age = (through - DAY(r["first"])).days
    survival = 1.0
    for offset in range(1, 61 + lag):
        day = age + offset
        risk = [
            p
            for p in cohort
            if p["id"] != r["id"]
            and (through - DAY(p["first"])).days >= day
            and (not p.get("delivered") or duration(p) >= day)
        ]
        if len(risk) < 10:
            return "fewer than 10 peers remaining at risk"
        survival *= 1 - sum(
            bool(p.get("delivered")) and duration(p) == day for p in risk
        ) / len(risk)
        r.setdefault("curve", {})[str(through + timedelta(days=offset))] = round(
            1 - survival, 4
        )
        if survival <= 0.5 and "p50" not in r:
            r["p50"] = str(through + timedelta(days=offset))
        if offset - lag in HORIZONS:
            r["probabilities"][str(offset - lag)] = round(1 - survival, 4)
            r["support"][str(offset - lag)] = len(risk)
    return None


def analyse(doc):
    issued = DAY(doc["issued"])
    groups = defaultdict(list)
    rows = {}
    for raw in doc["aircraft"]:
        r = dict(raw, probabilities={}, support={})
        if (
            r["id"] in rows
            or DAY(r["through"]) >= issued
            or r["vintage"][:10] > doc["issued"]
        ):
            raise ValueError("duplicate or future feed")
        if any(
            not r["coverage_start"] <= r[k] <= r["through"]
            for k in ("first", "delivered")
            if k in r
        ):
            raise ValueError("event outside coverage")
        rows[r["id"]] = r
        groups[group(r)].append(r)
    if not rows:
        raise ValueError("empty feed")
    pace = []
    anomalies = []
    for key, items in groups.items():
        end = DAY(key[-1])
        entered = [r for r in items if r.get("first")]
        active = [r for r in entered if not r.get("delivered")]
        for r in active:
            r["age"] = (end - DAY(r["first"])).days
            r["limited_by"] = forecast(r, entered, issued)
        if (end - DAY(key[-2])).days < 55:
            continue

        def count(event, lo):
            return sum(
                lo <= (end - DAY(r[event])).days < lo + 28 for r in items if event in r
            )

        series = dict(
            airport=key[0],
            maker=key[1],
            programme=key[2],
            through=str(end),
            first_28=count("first", 0),
            previous_first=count("first", 28),
            delivered_28=count("delivered", 0),
            previous_delivered=count("delivered", 28),
        )
        pace.append(series)
        baseline = [
            duration(r)
            for r in entered
            if "delivered" in r and (end - DAY(r["delivered"])).days >= 28
        ]
        if len(baseline) >= 10:
            threshold = max(14, 2 * median(baseline))
            affected = [
                r["id"] for r in active if r["age"] > threshold and r.get("hex")
            ]
            if (
                len(affected) >= 3
                and series["previous_delivered"] >= 5
                and series["delivered_28"] <= 0.75 * series["previous_delivered"]
            ):
                anomalies.append(
                    dict(
                        **series,
                        threshold_days=threshold,
                        affected=affected,
                        reason="Aged matched cohort and falling reported deliveries. Cause unknown.",
                    )
                )
    return dict(
        issued=doc["issued"],
        model="daily-survival-v1",
        aircraft=rows,
        pace=pace,
        anomalies=anomalies,
    )


def scorecard(db, current):
    """Only frozen forecasts whose full horizon has matured in matching coverage."""
    scores = defaultdict(list)
    for (payload,) in db.execute(
        "select body from snapshots where day < ?", (current["issued"],)
    ):
        old = json.loads(payload)
        for uid, pred in old["aircraft"].items():
            actual = current["aircraft"].get(uid)
            if (
                not actual
                or group(actual)[:3] != group(pred)[:3]
                or actual["coverage_start"] > pred["through"]
            ):
                continue
            for h, p in pred["probabilities"].items():
                cutoff = str(DAY(old["issued"]) + timedelta(days=int(h)))
                if actual["through"] >= cutoff:
                    scores[h].append(
                        (p, int(actual.get("delivered", "9999") <= cutoff))
                    )
    return [
        dict(
            days=h,
            n=len(s),
            mean_prediction=round(mean(p for p, y in s), 3) if s else None,
            reported_rate=round(mean(y for p, y in s), 3) if s else None,
            brier=round(mean((p - y) ** 2 for p, y in s), 4) if s else None,
        )
        for h in HORIZONS
        for s in [scores[str(h)]]
    ]


def freeze(db, doc, today):
    if doc["issued"] != str(today):
        raise ValueError("only today's observations may be issued")
    previous = latest(db)
    if previous and previous["issued"] >= doc["issued"]:
        raise ValueError("already frozen")
    current = analyse(doc)
    current["changes"] = []
    for uid, r in current["aircraft"].items():
        old = previous.get("aircraft", {}).get(uid, {})
        if old and (r.get("p50"), r["probabilities"], r.get("delivered")) != (
            old.get("p50"),
            old["probabilities"],
            old.get("delivered"),
        ):
            current["changes"].append(
                dict(
                    id=uid,
                    previous=old.get("p50"),
                    now=r.get("p50"),
                    before=old["probabilities"],
                    after=r["probabilities"],
                    delivered=r.get("delivered"),
                )
            )
    current["accuracy"] = scorecard(db, current)
    db.execute(
        "insert into snapshots values(?,?)", (doc["issued"], json.dumps(current))
    )
    return current


def latest(db, day=None):
    row = db.execute(
        "select body from snapshots where day<=? order by day desc limit 1",
        (day or "9999",),
    ).fetchone()
    return json.loads(row[0]) if row else {}


def parse_book(raw, watch=False):
    reader = csv.DictReader(io.StringIO(raw))
    if reader.fieldnames != ["id", "due", "capital_usd", "rent_usd_day"]:
        raise ValueError("CSV header")
    book = {}
    for row in reader:
        key = row["id"]
        if not key or key in book or len(key) > 128 or len(book) >= 500 or None in row:
            raise ValueError("invalid or duplicate aircraft")
        due = str(DAY(row["due"]))
        amounts = [float(row[k]) for k in ("capital_usd", "rent_usd_day")]
        if not all(math.isfinite(x) and 0 <= x <= 1e11 for x in amounts) or (
            watch and any(amounts)
        ):
            raise ValueError("invalid amounts")
        book[key] = dict(due=due, capital=amounts[0], rent=amounts[1])
    if not book:
        raise ValueError("empty book")
    return book


def portfolio(current, book, slip=0):
    result = []
    for uid, contract in book.items():
        r = current["aircraft"].get(uid, {})
        predicted = r.get("delivered") or r.get("p50")
        delay = None
        if predicted:
            delay = max(
                0,
                (DAY(predicted) - DAY(contract["due"])).days
                + (0 if r.get("delivered") else slip),
            )
        due = DAY(contract["due"])
        probability = None
        if r.get("delivered"):
            probability = int(DAY(predicted) <= due)
        elif r.get("curve") and due.toordinal() > slip:
            probability = r["curve"].get(str(due - timedelta(days=slip)))
        status = (
            "delivered"
            if r.get("delivered")
            else "unknown"
            if delay is None
            else "late"
            if delay
            else "at risk"
            if probability is not None and probability < 0.8
            else "on schedule"
        )
        result.append(
            dict(
                id=uid,
                due=contract["due"],
                status=status,
                on_time=probability,
                estimate=predicted,
                delay=delay,
                capital=contract["capital"] if status in ("late", "at risk") else 0,
                rent_loss=round(contract["rent"] * delay, 2)
                if delay is not None
                else None,
            )
        )
    return dict(
        rows=result,
        unknown=sum(r["status"] == "unknown" for r in result),
        exposed_usd=round(sum(r["capital"] for r in result), 2),
        rent_usd=round(sum(r["rent_loss"] or 0 for r in result), 2),
    )
