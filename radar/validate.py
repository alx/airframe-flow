"""Prediction validation v2 for the Radar daily survival forecast.

Pure functions over the walk-forward records (issued, id, days, p, y,
airport, programme): Brier skill scores against walk-forward naive and
historical-cohort baselines, calibration curves, cluster-bootstrap confidence
intervals (resampling aircraft, not rows), unique-aircraft counts and
breakdowns by programme and assembly site.
"""

from collections import defaultdict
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


def bootstrap_ci(rows, fn, n: int = 2000, seed: int = 0):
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


def with_baselines(records):
    """Attach walk-forward naive and cohort base rates to each record.

    The naive rate is the mean outcome of all *earlier* issues at the same
    horizon; the cohort rate restricts that to the same (airport, programme).
    Only strictly earlier issue dates feed a baseline, so no same- or
    later-issue outcome can leak into it.
    """
    out = []
    by_h = defaultdict(list)
    for r in records:
        by_h[r["days"]].append(r)
    for h, rows in by_h.items():
        by_date = defaultdict(list)
        for r in rows:
            by_date[r["issued"]].append(r)
        prior: list[int] = []
        cohort: dict = defaultdict(list)
        for issued in sorted(by_date):
            batch = by_date[issued]
            for r in batch:
                naive = _mean(prior)
                c = _mean(cohort[(r.get("airport"), r.get("programme"))])
                out.append(dict(r, naive=naive, cohort=c if c is not None else naive))
            prior.extend(r["y"] for r in batch)
            for r in batch:
                cohort[(r.get("airport"), r.get("programme"))].append(r["y"])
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


def skill(records, horizons=HORIZONS):
    """Brier skill scores against the naive and historical-cohort baselines."""
    recs = with_baselines(records)
    out = []
    for h in horizons:
        s = [r for r in recs if r["days"] == h and r.get("naive") is not None]
        if not s:
            out.append(dict(days=h, n=0, aircraft=0))
            continue
        model = brier(s)
        naive = _mean((r["naive"] - r["y"]) ** 2 for r in s)
        cohort = _mean((r["cohort"] - r["y"]) ** 2 for r in s)
        out.append(dict(
            days=h, n=len(s), aircraft=len({r["id"] for r in s}),
            mean_prediction=_r(_mean(r["p"] for r in s), 3),
            reported_rate=_r(_mean(r["y"] for r in s), 3),
            brier=_r(model),
            brier_ci=bootstrap_ci(s, brier),
            naive_brier=_r(naive),
            cohort_brier=_r(cohort),
            bss_naive=_r(_bss_naive(s), 3),
            bss_naive_ci=bootstrap_ci(s, _bss_naive),
            bss_cohort=_r(_bss_cohort(s), 3),
            bss_cohort_ci=bootstrap_ci(s, _bss_cohort),
        ))
    return out


def calibration(records, horizons=HORIZONS,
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


def breakdown(records, key="programme", horizons=HORIZONS):
    """Per-group Brier score, skill vs naive, and unique-aircraft counts."""
    recs = with_baselines(records)
    out = []
    for h in horizons:
        s = [r for r in recs if r["days"] == h]
        groups = defaultdict(list)
        for r in s:
            groups[r.get(key)].append(r)
        for name, rows in sorted(groups.items(), key=lambda kv: str(kv[0])):
            if not rows:
                continue
            model = brier(rows)
            naive = _mean((r["naive"] - r["y"]) ** 2 for r in rows
                          if r.get("naive") is not None)
            out.append(dict(
                days=h, group=name, n=len(rows), aircraft=len({r["id"] for r in rows}),
                mean_prediction=_r(_mean(r["p"] for r in rows), 3),
                reported_rate=_r(_mean(r["y"] for r in rows), 3),
                brier=_r(model),
                bss_naive=_r(1 - model / naive, 3) if model is not None and naive else None,
            ))
    return out


def unique_aircraft(records):
    return len({r["id"] for r in records})
