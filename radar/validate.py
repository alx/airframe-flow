"""Prediction validation v2 for the Radar daily survival forecast.

Pure functions over the walk-forward records (issued, id, days, p, y,
airport, programme): Brier skill scores against walk-forward naive and
historical-cohort baselines, calibration curves, cluster-bootstrap confidence
intervals (resampling aircraft, not rows), unique-aircraft counts and
breakdowns by programme and assembly site.
"""

from collections import defaultdict
from datetime import date, timedelta
from math import sqrt

HORIZONS = (7, 14, 30, 60)


def _mean(xs) -> float | None:
    xs = list(xs)
    return sum(xs) / len(xs) if xs else None


def _r(x: float | None, nd: int = 4) -> float | None:
    return round(x, nd) if x is not None else None


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float | None, float | None]:
    """Wilson score interval for a proportion."""
    if n == 0:
        return (None, None)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (round(max(0.0, c - h), 4), round(min(1.0, c + h), 4))


def brier(rows) -> float | None:
    return _mean((r["p"] - r["y"]) ** 2 for r in rows)


def bootstrap_ci(rows: list[dict], fn, n: int = 2000, seed: int = 0) -> tuple[float | None, float | None]:
    """Cluster bootstrap over aircraft ids: resample aircraft, keep all rows."""
    import random

    groups = defaultdict(list)
    for r in rows:
        groups[r["id"]].append(r)
    ids = list(groups)
    if not ids:
        return (None, None)
    rng = random.Random(seed)
    vals = []
    for _ in range(n):
        sample = []
        for _ in range(len(ids)):
            sample += groups[ids[rng.randrange(len(ids))]]
        v = fn(sample)
        if v is not None:
            vals.append(v)
    if not vals:
        return (None, None)
    vals.sort()
    return (round(vals[int(0.025 * len(vals))], 4),
            round(vals[min(len(vals) - 1, int(0.975 * len(vals)))], 4))


def available_date(record, h):
    """Date a record's outcome is fully matured and available.

    The outcome is determined once the window [issued, issued + h] has closed
    (issued + h), and a positive delivery must also have been published by
    then. A baseline at issue T only uses outcomes with available <= T - 1.
    """
    day = date.fromisoformat(record["issued"]) + timedelta(days=h)
    pub = record.get("delivered_pub")
    if record["y"] == 1 and pub:
        day = max(day, date.fromisoformat(pub))
    return day


def with_baselines(records: list[dict]) -> list[dict]:
    """Attach walk-forward naive and cohort base rates to each record.

    The naive rate is the mean outcome of records whose outcome was already
    fully matured and available before the issue date; the cohort rate
    restricts that to the same (airport, programme). No outcome that was not
    yet observable at the issue date can leak into a baseline.
    """
    out = []
    by_h = defaultdict(list)
    for r in records:
        by_h[r["days"]].append(r)
    for h, rows in by_h.items():
        by_date = defaultdict(list)
        for r in rows:
            by_date[r["issued"]].append(r)
        ordered = sorted(rows, key=lambda r: available_date(r, h))
        prior: list[int] = []
        cohort: dict = defaultdict(list)
        idx = 0
        for issued in sorted(by_date):
            limit = date.fromisoformat(issued) - timedelta(days=1)
            while idx < len(ordered) and available_date(ordered[idx], h) <= limit:
                m = ordered[idx]
                prior.append(m["y"])
                cohort[(m.get("airport"), m.get("programme"))].append(m["y"])
                idx += 1
            for r in by_date[issued]:
                naive = _mean(prior)
                c = _mean(cohort[(r.get("airport"), r.get("programme"))])
                out.append(dict(r, naive=naive, cohort=c if c is not None else naive))
    return out


def _bss_naive(rows) -> float | None:
    model = brier(rows)
    naive = _mean((r["naive"] - r["y"]) ** 2 for r in rows if r.get("naive") is not None)
    if model is None or not naive:
        return None
    return 1 - model / naive


def _bss_cohort(rows) -> float | None:
    model = brier(rows)
    cohort = _mean((r["cohort"] - r["y"]) ** 2 for r in rows if r.get("cohort") is not None)
    if model is None or not cohort:
        return None
    return 1 - model / cohort


def skill(records: list[dict], horizons=HORIZONS, bootstrap_n: int = 2000) -> list[dict]:
    """Brier skill scores against the naive and historical-cohort baselines."""
    recs = with_baselines(records)
    out = []
    for h in horizons:
        all_h = [r for r in recs if r["days"] == h]
        s = [r for r in all_h if r.get("naive") is not None]
        if not s:
            out.append(dict(
                days=h, n=0, aircraft=0,
                model_n=len(all_h), model_aircraft=len({r["id"] for r in all_h}),
                model_brier=_r(brier(all_h)) if all_h else None,
                model_mean_prediction=_r(_mean(r["p"] for r in all_h), 3) if all_h else None,
                model_reported_rate=_r(_mean(r["y"] for r in all_h), 3) if all_h else None,
            ))
            continue
        model = brier(s)
        naive = _mean((r["naive"] - r["y"]) ** 2 for r in s)
        cohort = _mean((r["cohort"] - r["y"]) ** 2 for r in s)
        out.append(dict(
            days=h, n=len(s), aircraft=len({r["id"] for r in s}),
            mean_prediction=_r(_mean(r["p"] for r in s), 3),
            reported_rate=_r(_mean(r["y"] for r in s), 3),
            brier=_r(model),
            brier_ci=bootstrap_ci(s, brier, n=bootstrap_n),
            naive_brier=_r(naive),
            cohort_brier=_r(cohort),
            bss_naive=_r(_bss_naive(s), 3),
            bss_naive_ci=bootstrap_ci(s, _bss_naive, n=bootstrap_n),
            bss_cohort=_r(_bss_cohort(s), 3),
            bss_cohort_ci=bootstrap_ci(s, _bss_cohort, n=bootstrap_n),
        ))
    return out


def calibration(records: list[dict], horizons=HORIZONS,
                edges=(0, 0.2, 0.4, 0.6, 0.8, 1.0001)):
    """Reliability curve: predicted vs observed rate per probability bin."""
    out = {}
    for h in horizons:
        s = [r for r in records if r["days"] == h]
        bins = []
        for lo, hi in zip(edges, edges[1:]):
            b = [r for r in s if lo <= r["p"] < hi]
            k = sum(r["y"] for r in b)
            n = len(b)
            bins.append(dict(
                lo=lo, hi=min(hi, 1.0), n=n, aircraft=len({r["id"] for r in b}),
                mean_prediction=_r(_mean(r["p"] for r in b), 3),
                observed=round(k / n, 3) if n else None,
                ci=wilson(k, n),
            ))
        out[h] = bins
    return out


def breakdown(records: list[dict], key: str = "programme", horizons=HORIZONS) -> list[dict]:
    """Per-group Brier score, skill vs naive and cohort, unique-aircraft counts.

    Model and baselines are always scored on the identical record set: records
    with both a naive and a cohort baseline available.
    """
    recs = with_baselines(records)
    out = []
    for h in horizons:
        s = [r for r in recs if r["days"] == h
             and r.get("naive") is not None and r.get("cohort") is not None]
        groups = defaultdict(list)
        for r in s:
            groups[r.get(key)].append(r)
        for name, rows in sorted(groups.items(), key=lambda kv: str(kv[0])):
            if not rows:
                continue
            model = brier(rows)
            naive = _mean((r["naive"] - r["y"]) ** 2 for r in rows)
            cohort = _mean((r["cohort"] - r["y"]) ** 2 for r in rows)
            out.append(dict(
                days=h, group=name, n=len(rows), aircraft=len({r["id"] for r in rows}),
                mean_prediction=_r(_mean(r["p"] for r in rows), 3),
                reported_rate=_r(_mean(r["y"] for r in rows), 3),
                brier=_r(model),
                naive_brier=_r(naive),
                cohort_brier=_r(cohort),
                bss_naive=_r(1 - model / naive, 3) if model is not None and naive else None,
                bss_cohort=_r(1 - model / cohort, 3) if model is not None and cohort else None,
            ))
    return out


def unique_aircraft(records: list[dict]) -> int:
    return len({r["id"] for r in records})
