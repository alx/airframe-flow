#!/usr/bin/env python3
"""Reconstruct temporal aircraft identities and infer first-flight / delivery events.

Reads only the locally ingested 2026 adsb.lol daily tiers (the three Airbus
sites and the assembly research airports): no archive is downloaded.

ICAO addresses and test registrations are reused across airframes on the
factory line, so each ICAO is split into contiguous temporal identities by
callsign serial (MSN) hint, aircraft type and registration series. A
test-to-customer registration change stays one identity and is timestamped at
its first observation.

Events are inferred from ADS-B evidence - test registrations, test callsigns,
serial numbers in callsigns, airborne departures from a programme-compatible
factory geofence and verified factory-origin departures - carry provenance and
a confidence level, and stay separate from the verified ground truth in the
trade-press and Airbus reference files.
"""
from __future__ import annotations

import argparse
import bisect
import json
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

import polars as pl

import assembly
import siteconfig

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data" / "assembly" / "lifecycle"
GEOFENCE = ROOT / "config" / "geofences" / "toulouse.geojson"
PHILS = ROOT / "data" / "reference" / "phils" / "deliveries.json"

TEST_REG = ("F-WW", "F-WZ", "F-WX", "D-AV", "D-AU", "D-AX")
TEST_CALLSIGN = ("AIB", "ABK", "EVX", "ATR", "FWZ", "FWX")
AIRBORNE_FT = 3000      # an actual airborne departure, not a taxi/run-up
MIN_SITE_COVERAGE = 0.8  # share of days a site must observe to be comparable
SOURCE = "adsb.lol local 2026 daily tiers"
METHOD = "lifecycle-v2"

COLS = ["date", "icao", "registration", "actype", "callsign", "first_ts", "last_ts",
        "points", "was_on_ground", "max_alt_ft", "min_dist_km",
        "dep_airport", "dep_in_region", "arr_airport", "arr_in_region"]


def daily_paths(root: Path = ROOT):
    """Every locally ingested daily tier as (code, date, path), deduplicated."""
    seen = set()
    out = []
    for sid in siteconfig.site_ids():
        site = siteconfig.load_site(sid)
        for p in sorted(site.daily.glob("????-??-??.parquet")):
            if ".points." in p.name:
                continue
            key = (site.icao, p.stem)
            if key not in seen:
                seen.add(key)
                out.append((site.icao, p.stem, p))
    for code in assembly.AIRPORTS:
        folder = root / "data" / "assembly" / code / "daily"
        if not folder.exists():
            continue
        for p in sorted(folder.glob("????-??-??.parquet")):
            if ".points." in p.name:
                continue
            key = (code, p.stem)
            if key not in seen:
                seen.add(key)
                out.append((code, p.stem, p))
    return out


def load_daily(paths) -> pl.DataFrame:
    """Concatenate the local daily tiers with a site column and full schema."""
    frames = []
    for code, date, path in paths:
        schema = pl.read_parquet_schema(path)
        cols = [c for c in COLS if c in schema]
        df = pl.read_parquet(path, columns=cols)
        for c in COLS:
            if c not in df.columns:
                df = df.with_columns(pl.lit(None).alias(c))
        df = df.drop("date").with_columns(
            pl.lit(code).alias("site"), pl.lit(date).alias("date"))
        frames.append(df.select(["site", *COLS]))
    return pl.concat(frames) if frames else pl.DataFrame(schema={c: pl.Utf8 for c in COLS})


def classify(registration, callsign):
    """Return the matching test-registration and test-callsign prefixes."""
    reg = (registration or "").upper()
    cs = (callsign or "").upper()
    treg = next((p for p in TEST_REG if reg.startswith(p)), None)
    tcs = next((p for p in TEST_CALLSIGN if cs.startswith(p)), None)
    return treg, tcs


def _is_test_reg(registration):
    return classify(registration, None)[0] is not None


def msn_hint(callsign):
    """Serial digits embedded in a test callsign (e.g. 13440R3A -> 13440).

    Only 3-5 digit runs count: sequence numbers such as ``AIB01IG`` are not
    serial numbers and must not split an identity.
    """
    cs = (callsign or "").upper()
    m = re.match(r"^(?:4Y)?(\d{3,5})", cs)
    if m:
        return m.group(1)
    m = re.match(r"^(?:AIB|ABK|ATR|EVX|FWZ|FWX)(\d{3,5})", cs)
    return m.group(1) if m else None


def _programme(actype):
    """(maker, family) for an ICAO type code, or (None, None)."""
    for family, codes in assembly.REGISTRY["types"].items():
        if actype in codes:
            for spec in assembly.AIRPORTS.values():
                for maker, families in spec["lines"].items():
                    if family in families:
                        return maker, family
    return None, None


def _compatible(site, maker, family):
    """True when the factory builds that maker's programme (geofence compatible)."""
    spec = assembly.AIRPORTS.get(site) or {}
    return bool(maker and family and family in spec.get("lines", {}).get(maker, []))


def observation_coverage(frame: pl.DataFrame, start=None, end=None) -> dict:
    """Per-site observation coverage: observed days vs calendar days in the window.

    Returns {site: dict(first, last, days, window_days, coverage, aircraft,
    rows, movement_days, dates)}. The window defaults to the frame's date range.
    """
    if frame.height == 0:
        return {}
    all_dates = frame["date"].drop_nulls().unique().sort().to_list()
    if not all_dates:
        return {}
    start = start or all_dates[0]
    end = end or all_dates[-1]
    window = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
    out: dict[str, dict] = {}
    for site in sorted(frame["site"].drop_nulls().unique().to_list()):
        sub = frame.filter((pl.col("site") == site)
                           & (pl.col("date") >= start) & (pl.col("date") <= end))
        if sub.height == 0:
            continue
        ds = sub["date"].unique().sort().to_list()
        mov = sub.filter(pl.col("dep_airport").is_not_null()
                         | pl.col("arr_airport").is_not_null())
        out[site] = dict(
            first=ds[0], last=ds[-1], days=len(ds), window_days=window,
            coverage=round(len(ds) / window, 3),
            aircraft=sub["icao"].n_unique(), rows=sub.height,
            movement_days=mov["date"].n_unique(), dates=ds)
    return out


def comparable_sites(coverage: dict, min_coverage: float = MIN_SITE_COVERAGE) -> list[str]:
    """Sites whose observation coverage is sufficient to compare metrics."""
    return sorted(s for s, st in coverage.items()
                  if (st.get("coverage") or 0) >= min_coverage)


def airport_window_coverage(coverage: dict, site: str, start: str, end: str) -> dict | None:
    """Airport-specific observation maturity over the forecast window [start, end].

    Uses only the originating airport's own observed dates: another airport's
    coverage never extends eligibility. Returns dict(days, window_days,
    density, through) or None when the site has no coverage entry.
    """
    sites = (coverage.get("sites") if isinstance(coverage, dict)
             and "sites" in coverage else coverage) or {}
    st = sites.get(site)
    if not st:
        return None
    dates = st.get("dates")
    if not dates:
        return None
    n = bisect.bisect_right(dates, end) - bisect.bisect_left(dates, start)
    window = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
    return dict(days=n, window_days=window,
                density=round(n / window, 3) if window > 0 else 0.0,
                through=dates[-1])


def airport_window_eligible(coverage: dict, site: str, start: str, end: str,
                           min_coverage: float = MIN_SITE_COVERAGE) -> bool:
    """True when the airport's own coverage reaches ``end`` with sufficient density."""
    wc = airport_window_coverage(coverage, site, start, end)
    return bool(wc and wc["through"] >= end and wc["density"] >= min_coverage)


def coverage_for_window(doc: dict, start: str, end: str) -> dict:
    """Per-site coverage restricted to [start, end] from a coverage document."""
    window = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
    out: dict[str, dict] = {}
    for site, st in (doc.get("sites") or {}).items():
        ds = [d for d in st.get("dates", []) if start <= d <= end]
        out[site] = dict(first=ds[0] if ds else None, last=ds[-1] if ds else None,
                         days=len(ds), window_days=window,
                         coverage=round(len(ds) / window, 3), dates=ds)
    return out


def temporal_identities(frame: pl.DataFrame) -> list[dict]:
    """Split each ICAO address into contiguous temporal aircraft identities.

    A new identity starts when the callsign serial hint, the aircraft type or
    the registration series changes (reused ICAO/registration). A test to
    customer registration change stays one identity and is recorded as a
    timestamped transition at its first observation.
    """
    by_icao: dict[str, list[dict]] = defaultdict(list)
    for r in frame.sort(["date"]).iter_rows(named=True):
        if r.get("icao"):
            by_icao[r["icao"]].append(r)
    out: list[dict] = []
    for icao, rows in by_icao.items():
        segs: list[dict] = []
        cur: dict | None = None
        for r in rows:
            hint = msn_hint(r.get("callsign"))
            reg = r.get("registration")
            actype = r.get("actype")
            boundary = cur is None
            if cur is not None:
                if hint and cur["msn_hint"] and hint != cur["msn_hint"]:
                    boundary = True
                if actype and cur["actype"] and actype != cur["actype"]:
                    boundary = True
                if reg and cur["registration"] and reg != cur["registration"]:
                    if _is_test_reg(reg) == _is_test_reg(cur["registration"]):
                        boundary = True   # reused registration/address
            if boundary:
                cur = dict(
                    id=f"{icao}#{len(segs)}", icao=icao, msn_hint=hint,
                    msn_hint_date=r["date"] if hint else None, actype=actype,
                    registration=reg, registrations=[], first=None, first_site=None,
                    first_registration=None, first_callsign=None, first_actype=None,
                    last=None, last_site=None, days=0, sites=Counter(),
                    callsigns=Counter(), actypes=Counter(), flight_days=[],
                    movements=[], out_of_region=[],
                )
                segs.append(cur)
            assert cur is not None
            if cur["first"] is None:
                cur["first"] = r["date"]
                cur["first_site"] = r["site"]
                cur["first_registration"] = reg
                cur["first_callsign"] = r.get("callsign")
                cur["first_actype"] = actype
            cur["last"] = r["date"]
            cur["last_site"] = r["site"]
            cur["days"] += 1
            cur["sites"][r["site"]] += 1
            if hint and not cur["msn_hint"]:
                cur["msn_hint"] = hint
                cur["msn_hint_date"] = r["date"]
            if reg:
                if not cur["registrations"] or cur["registrations"][-1][1] != reg:
                    cur["registrations"].append((r["date"], reg))
                cur["registration"] = reg
            if actype:
                cur["actype"] = cur["actype"] or actype
                cur["actypes"][actype] += 1
            if r.get("callsign"):
                cur["callsigns"][r["callsign"]] += 1
            day = dict(date=r["date"], site=r["site"], max_alt_ft=r.get("max_alt_ft"),
                       dep_airport=r.get("dep_airport"),
                       dep_in_region=r.get("dep_in_region"),
                       arr_airport=r.get("arr_airport"),
                       arr_in_region=r.get("arr_in_region"))
            cur["flight_days"].append(day)
            if day["dep_airport"] or day["arr_airport"]:
                cur["movements"].append(day)
                if day["arr_in_region"] is False and day["arr_airport"]:
                    cur["out_of_region"].append(day)
        out.extend(segs)
    return out


def factory_origin(mv, site):
    """True when a movement's departure origin is the observed factory site.

    The movement's observation site must equal the attributed factory site even
    when the departure airport is missing; a departure airport that conflicts
    with the observation site is rejected.
    """
    if mv.get("site") != site:
        return False
    dep = mv.get("dep_airport")
    if dep is not None and dep != site:
        return False
    return dep == site or (dep is None and mv.get("dep_in_region") is True)


def registration_at(identity, day):
    """The registration observed for the identity on ``day`` (no future leakage)."""
    reg = None
    for d, value in identity["registrations"]:
        if d <= day:
            reg = value
    return reg


def registration_transition(identity):
    """First test -> customer registration change as (date, new registration)."""
    regs = identity["registrations"]
    for i in range(1, len(regs)):
        if _is_test_reg(regs[i - 1][1]) and not _is_test_reg(regs[i][1]):
            return regs[i]
    return None


def infer_first_flights(identities: list[dict]) -> list[dict]:
    """First-flight candidates: test aircraft with an airborne factory departure."""
    events = []
    for ident in identities:
        site = ident["first_site"]
        if site not in assembly.AIRPORTS:
            continue
        treg, tcs = classify(ident["first_registration"], ident["first_callsign"])
        if not (treg or tcs):
            continue   # a first flight needs a test registration or callsign
        maker, family = _programme(ident["first_actype"])
        if not _compatible(site, maker, family):
            continue   # the factory geofence must be compatible with the programme
        dep = None
        for d in ident["flight_days"]:
            if factory_origin(d, site) and (d["max_alt_ft"] or 0) >= AIRBORNE_FT:
                dep = d
                break
        if dep is None:
            continue   # no actual airborne departure evidence
        signals = sum(bool(x) for x in (treg, tcs))
        confidence = "high" if signals >= 2 else "medium"
        evidence = []
        if treg:
            evidence.append(f"test_registration:{treg}")
        if tcs:
            evidence.append(f"test_callsign:{tcs}")
        evidence.append(f"factory_geofence:{site}:{family}")
        evidence.append(f"airborne_departure:{dep['date']}:max_alt_ft={dep['max_alt_ft']}")
        # only an MSN hint observed on or before the event may be used
        hint = (ident["msn_hint"] if ident.get("msn_hint_date")
                and ident["msn_hint_date"] <= dep["date"] else None)
        if hint:
            evidence.append(f"msn_hint:{hint}")
        events.append(dict(
            kind="first_flight", status="inferred", identity=ident["id"],
            icao=ident["icao"], site=site, date=dep["date"],
            registration=ident["first_registration"],
            callsign=ident["first_callsign"], actype=ident["first_actype"],
            maker=maker, programme=family, msn_hint=hint,
            confidence=confidence, evidence=evidence,
            provenance=dict(source=SOURCE, method=METHOD),
        ))
    return sorted(events, key=lambda e: (e["date"], e["identity"]))


def _independent_delivery_evidence(ident, date):
    """Independent support for a delivery on the first-flight date itself."""
    trans = registration_transition(ident)
    if trans is not None and trans[0] <= date:
        return f"registration_transition:{ident['registrations'][0][1]}->{trans[1]}"
    return None


def infer_deliveries(identities: list[dict], first_flights: list[dict]) -> list[dict]:
    """Delivery evidence and registration transitions, kept distinct.

    delivery_candidate: a verified factory-origin departure (origin is the
    observed factory site, arrival outside the region) after the first flight.
    registration_transition: a test-to-customer registration change at its
    first observation. A registration change is NOT factory-origin delivery
    evidence and is reported as its own kind.
    The registration reported is the one observed at the event date.
    """
    first = {e["identity"]: e for e in first_flights}
    events = []
    for ident in identities:
        ff = first.get(ident["id"])
        if not ff:
            continue
        site = ff["site"]
        after = []
        for mv in ident["out_of_region"]:
            if not (factory_origin(mv, site) and mv.get("dep_airport") == site):
                continue
            if mv["date"] < ff["date"]:
                continue
            if mv["date"] == ff["date"] and not _independent_delivery_evidence(
                    ident, mv["date"]):
                continue   # the same flight cannot be both first flight and delivery
            after.append(mv)
        if after:
            mv = after[0]
            events.append(dict(
                kind="delivery_candidate", status="inferred", identity=ident["id"],
                icao=ident["icao"], site=site, date=mv["date"],
                registration=registration_at(ident, mv["date"]),
                dep_airport=mv["dep_airport"], arr_airport=mv["arr_airport"],
                actype=ff.get("actype"), maker=ff.get("maker"),
                programme=ff.get("programme"), confidence="high",
                evidence=[f"factory_origin_departure:{mv['dep_airport']}",
                          f"out_of_region_arrival:{mv['arr_airport']}"]
                + ([_independent_delivery_evidence(ident, mv["date"])]
                   if mv["date"] == ff["date"] else []),
                provenance=dict(source=SOURCE, method=METHOD)))
            continue
        trans = registration_transition(ident)
        if trans:
            date, reg = trans
            events.append(dict(
                kind="registration_transition", status="inferred",
                identity=ident["id"], icao=ident["icao"], site=site,
                date=date, registration=reg,
                dep_airport=None, arr_airport=None,
                actype=ff.get("actype"), maker=ff.get("maker"),
                programme=ff.get("programme"), confidence="medium",
                evidence=[f"registration_transition:{ident['registrations'][0][1]}->{reg}"],
                provenance=dict(source=SOURCE, method=METHOD)))
    return sorted(events, key=lambda e: (e["date"], e["identity"]))


def reconcile(events, phils, coverage=None):
    """Precision and recall over comparable sites and dates.

    The denominator only includes inferred events at the sites and dates the
    verified reference covers that also have sufficient observation coverage
    (a site's coverage must reach MIN_SITE_COVERAGE and the (site, date) must
    be an observed day); events at uncovered sites (e.g. Hamburg) or uncovered
    dates are not counted as misses.
    """
    cov = phils.get("coverage") or {}
    start, end = cov.get("from"), cov.get("to")

    def near(da, db, days=2):
        return abs((date.fromisoformat(da) - date.fromisoformat(db)).days) <= days

    site_alias = {"LFBO": "toulouse", "KBFM": "mobile", "CYMX": "mirabel"}
    name_to_code = {v: k for k, v in site_alias.items()}

    def covered(site_name, day):
        """True when the site has an observation tier on that date."""
        if coverage is None:
            return True
        code = name_to_code.get(site_name, site_name)
        dates = (coverage.get(code) or {}).get("dates")
        return dates is None or day in dates

    out = {}
    for kind, ref_kind in (("first_flight", "first_flights"),
                           ("delivery_candidate", "deliveries")):
        inferred = [e for e in events if e["kind"] == kind]
        ref = phils.get(ref_kind, [])
        ref_sites = {r.get("site") for r in ref}
        comparable = sorted(
            s for s in ref_sites
            if coverage is None
            or ((coverage.get(name_to_code.get(s, s)) or {}).get("coverage") or 0)
            >= MIN_SITE_COVERAGE)
        period = [e for e in inferred
                  if (not start or (start <= e["date"] <= end))
                  and site_alias.get(e["site"], e["site"]) in comparable
                  and covered(site_alias.get(e["site"], e["site"]), e["date"])]
        ref_period = [r for r in ref
                      if (not start or (start <= r["date"] <= end))
                      and r.get("site") in comparable
                      and covered(r.get("site"), r["date"])]
        matched_i = set()
        matched_r = set()
        for i, e in enumerate(period):
            for j, r in enumerate(ref_period):
                if j in matched_r:
                    continue
                if site_alias.get(e["site"], e["site"]) != r.get("site"):
                    continue
                if not near(e["date"], r["date"]):
                    continue
                same_reg = e.get("registration") and e["registration"] in (
                    r.get("registration"), r.get("test_registration"))
                if same_reg or (e.get("msn_hint") and e["msn_hint"] == r.get("msn")):
                    matched_i.add(i)
                    matched_r.add(j)
                    break
        out[kind] = dict(
            inferred_total=len(inferred),
            inferred_in_period=len(period),
            reference=len(ref_period),
            reference_total=len(ref),
            matched=len(matched_i),
            precision=round(len(matched_i) / len(period), 3) if period else None,
            recall=round(len(matched_i) / len(ref_period), 3) if ref_period else None,
            period=[start, end],
            comparable_sites=comparable,
            excluded_sites=sorted(ref_sites - set(comparable)),
            by_confidence=dict(Counter(e["confidence"] for e in period)),
        )
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()
    frame = load_daily(daily_paths())
    identities = temporal_identities(frame)
    first = infer_first_flights(identities)
    events = first + infer_deliveries(identities, first)
    try:
        phils = json.loads(PHILS.read_text())
    except (OSError, ValueError) as exc:
        print(f"warning: cannot read {PHILS}: {exc}")
        phils = {}
    phils_cov = phils.get("coverage") or {}
    cov_all = observation_coverage(frame)
    if phils_cov.get("from") and phils_cov.get("to"):
        cov_period = observation_coverage(frame, phils_cov["from"], phils_cov["to"])
    else:
        cov_period = cov_all
    rec = reconcile(events, phils, cov_period)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    (out / "lifecycles.json").write_text(json.dumps(dict(
        generated_at=stamp, source=SOURCE, method=METHOD,
        aircraft_addresses=frame.select("icao").unique().height,
        identities=len(identities),
        lifecycles={i["id"]: dict(icao=i["icao"], first=i["first"], last=i["last"],
                                  days=i["days"], sites=dict(i["sites"]),
                                  registrations=[list(x) for x in i["registrations"]],
                                  actypes=dict(i["actypes"].most_common(3)),
                                  msn_hint=i["msn_hint"])
                    for i in identities}), indent=1))
    (out / "inferred_events.json").write_text(json.dumps(dict(
        generated_at=stamp, source=SOURCE, method=METHOD,
        note="Inferred from ADS-B evidence; not verified ground truth.",
        events=events), indent=1))
    (out / "observation_coverage.json").write_text(json.dumps(dict(
        generated_at=stamp, source=SOURCE, method=METHOD,
        min_site_coverage=MIN_SITE_COVERAGE,
        sites=cov_all), indent=1))
    (out / "reconciliation.json").write_text(json.dumps(dict(
        generated_at=stamp, reference="phils deliveries.json (trade press, verified)",
        min_site_coverage=MIN_SITE_COVERAGE,
        site_coverage={k: {kk: vv for kk, vv in v.items() if kk != "dates"}
                       for k, v in cov_period.items()},
        summary=rec), indent=1))
    print(f"lifecycle: {len(identities)} temporal identities, {len(events)} inferred events")
    print(json.dumps(rec, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
