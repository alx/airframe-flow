#!/usr/bin/env python3
"""Reconstruct aircraft lifecycles and infer first-flight / delivery candidates.

Reads only the locally ingested 2026 adsb.lol daily tiers (the three Airbus
sites and the assembly research airports): no archive is downloaded. Events
are inferred from ADS-B evidence - test registrations, test callsigns, serial
numbers in callsigns, movements and factory geofences - carry provenance and
a confidence level, and stay separate from the verified ground truth in the
trade-press and Airbus reference files.
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import polars as pl

import assembly
import siteconfig

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data" / "assembly" / "lifecycle"
GEOFENCE = ROOT / "config" / "geofences" / "toulouse.geojson"
PHILS = ROOT / "data" / "reference" / "phils" / "deliveries.json"
AIRBUS = ROOT / "data" / "reference" / "airbus" / "deliveries-all.parquet"

TEST_REG = ("F-WW", "F-WZ", "F-WX", "D-AV", "D-AU", "D-AX")
TEST_CALLSIGN = ("AIB", "ABK", "EVX", "ATR", "FWZ", "FWX")
SOURCE = "adsb.lol local 2026 daily tiers"
METHOD = "lifecycle-v1"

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


def msn_hint(callsign):
    """Serial digits embedded in a test callsign (e.g. 13440R3A -> 13440)."""
    m = re.search(r"\d{3,5}", callsign or "")
    return m.group(0) if m else None


def build_lifecycles(frame: pl.DataFrame) -> dict:
    """Per-ICAO lifecycle summary from the daily tiers."""
    out: dict = {}
    for r in frame.sort(["date"]).iter_rows(named=True):
        icao = r.get("icao")
        if not icao:
            continue
        life = out.get(icao)
        if life is None:
            life = out[icao] = dict(
                icao=icao, first=r["date"], first_site=r["site"],
                first_registration=r.get("registration"), first_callsign=r.get("callsign"),
                first_actype=r.get("actype"), first_max_alt_ft=r.get("max_alt_ft"),
                first_was_on_ground=r.get("was_on_ground"),
                first_dep_airport=r.get("dep_airport"),
                first_dep_in_region=r.get("dep_in_region"),
                first_arr_airport=r.get("arr_airport"),
                first_arr_in_region=r.get("arr_in_region"),
                last=r["date"], last_site=r["site"], days=0,
                sites=Counter(), registrations=[], callsigns=Counter(),
                actypes=Counter(), movements=[], out_of_region=[], flight_days=[],
            )
        life["last"] = r["date"]
        life["last_site"] = r["site"]
        life["days"] += 1
        life["sites"][r["site"]] += 1
        reg = r.get("registration")
        if reg and reg not in life["registrations"]:
            life["registrations"].append(reg)
        cs = r.get("callsign")
        if cs:
            life["callsigns"][cs] += 1
        if r.get("actype"):
            life["actypes"][r["actype"]] += 1
        life["flight_days"].append(dict(date=r["date"], max_alt_ft=r.get("max_alt_ft"),
                                        dep_in_region=r.get("dep_in_region"),
                                        dep_airport=r.get("dep_airport"),
                                        arr_in_region=r.get("arr_in_region"),
                                        arr_airport=r.get("arr_airport")))
        if r.get("dep_airport") or r.get("arr_airport"):
            mv = dict(date=r["date"], dep_airport=r.get("dep_airport"),
                      dep_in_region=r.get("dep_in_region"),
                      arr_airport=r.get("arr_airport"),
                      arr_in_region=r.get("arr_in_region"))
            life["movements"].append(mv)
            if r.get("arr_in_region") is False and r.get("arr_airport"):
                life["out_of_region"].append(mv)
    return out


def _programme(actype):
    """(maker, family) for an ICAO type code, or (None, None)."""
    for family, codes in assembly.REGISTRY["types"].items():
        if actype in codes:
            for code, spec in assembly.AIRPORTS.items():
                for maker, families in spec["lines"].items():
                    if family in families:
                        return maker, family
    return None, None


def infer_first_flights(lives: dict) -> list[dict]:
    """First-flight candidates: test aircraft taking off from a FAL."""
    events = []
    for icao, life in lives.items():
        site = life["first_site"]
        if site not in assembly.AIRPORTS:
            continue
        treg, tcs = classify(life["first_registration"], life["first_callsign"])
        if not (treg or tcs):
            continue   # a first flight needs a test registration or callsign
        # first day with an airborne departure at the factory site
        day = None
        alt = None
        for d in life["flight_days"]:
            if d["date"] < life["first"]:
                continue
            if d["dep_in_region"] or (d["max_alt_ft"] or 0) >= 3000:
                day, alt = d["date"], d["max_alt_ft"]
                break
        if day is None:
            day = life["first"]
        signals = sum(bool(x) for x in (treg, tcs))
        confidence = "high" if signals >= 2 else "medium"
        evidence = []
        if treg:
            evidence.append(f"test_registration:{treg}")
        if tcs:
            evidence.append(f"test_callsign:{tcs}")
        if alt:
            evidence.append(f"airborne:max_alt_ft={alt}")
        hint = msn_hint(life["first_callsign"])
        if hint:
            evidence.append(f"msn_hint:{hint}")
        maker, family = _programme(life["first_actype"])
        events.append(dict(
            kind="first_flight", status="inferred", icao=icao, site=site,
            date=day, registration=life["first_registration"],
            callsign=life["first_callsign"], actype=life["first_actype"],
            maker=maker, programme=family, msn_hint=hint,
            confidence=confidence, evidence=evidence,
            provenance=dict(source=SOURCE, method=METHOD),
        ))
    return sorted(events, key=lambda e: (e["date"], e["icao"]))


def infer_deliveries(lives: dict, first_flights: list[dict]) -> list[dict]:
    """Delivery candidates for inferred first-flight aircraft.

    High: a departure from the factory to an out-of-region airport after the
    first flight. Medium: the registration changes from the test series to a
    customer registration.
    """
    first = {e["icao"]: e for e in first_flights}
    events = []
    for icao, ff in first.items():
        life = lives[icao]
        after = [mv for mv in life["out_of_region"] if mv["date"] >= ff["date"]]
        if after:
            mv = after[0]
            maker, family = _programme(ff.get("actype"))
            events.append(dict(
                kind="delivery_candidate", status="inferred", icao=icao,
                site=mv.get("dep_airport") or ff["site"], date=mv["date"],
                registration=life["registrations"][-1] if life["registrations"] else None,
                dep_airport=mv.get("dep_airport"), arr_airport=mv.get("arr_airport"),
                actype=ff.get("actype"), maker=maker, programme=family,
                confidence="high",
                evidence=[f"departure:{mv.get('dep_airport')}",
                          f"out_of_region_arrival:{mv.get('arr_airport')}"],
                provenance=dict(source=SOURCE, method=METHOD)))
            continue
        # registration change from a test series to a customer registration
        test_regs = [r for r in life["registrations"]
                     if classify(r, None)[0] is not None]
        others = [r for r in life["registrations"] if r not in test_regs]
        if test_regs and others:
            events.append(dict(
                kind="delivery_candidate", status="inferred", icao=icao,
                site=ff["site"], date=life["last"], registration=others[-1],
                dep_airport=None, arr_airport=None,
                actype=ff.get("actype"), maker=ff.get("maker"),
                programme=ff.get("programme"),
                confidence="medium",
                evidence=[f"registration_change:{test_regs[0]}->{others[-1]}"],
                provenance=dict(source=SOURCE, method=METHOD)))
    return sorted(events, key=lambda e: (e["date"], e["icao"]))


def reconcile(events, phils):
    """Match inferred events against the verified trade-press reference."""
    def key_match(a, b, field):
        return a.get(field) and b.get(field) and a[field] == b[field]

    def near(da, db, days=2):
        from datetime import date
        return abs((date.fromisoformat(da) - date.fromisoformat(db)).days) <= days

    site_alias = {"LFBO": "toulouse", "KBFM": "mobile", "CYMX": "mirabel"}
    out = {}
    for kind, ref_kind in (("first_flight", "first_flights"),
                           ("delivery_candidate", "deliveries")):
        inferred = [e for e in events if e["kind"] == kind]
        ref = phils.get(ref_kind, [])
        matched_i = set()
        matched_r = set()
        for i, e in enumerate(inferred):
            for j, r in enumerate(ref):
                if j in matched_r:
                    continue
                same_site = site_alias.get(e["site"], e["site"]) == r.get("site")
                if not same_site or not near(e["date"], r["date"]):
                    continue
                same_reg = any(x and x == r.get(f)
                               for x in (e.get("registration"),)
                               for f in ("registration", "test_registration"))
                if same_reg or (e.get("msn_hint") and e["msn_hint"] == r.get("msn")):
                    matched_i.add(i)
                    matched_r.add(j)
                    break
        out[kind] = dict(
            inferred=len(inferred), reference=len(ref),
            matched=len(matched_i),
            inferred_only=len(inferred) - len(matched_i),
            reference_only=len(ref) - len(matched_r),
            by_confidence=dict(Counter(e["confidence"] for e in inferred)),
        )
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()
    paths = daily_paths()
    frame = load_daily(paths)
    lives = build_lifecycles(frame)
    first = infer_first_flights(lives)
    events = first + infer_deliveries(lives, first)
    try:
        phils = json.loads(PHILS.read_text())
    except (OSError, ValueError) as exc:
        print(f"warning: cannot read {PHILS}: {exc}")
        phils = {}
    rec = reconcile(events, phils)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    (out / "lifecycles.json").write_text(json.dumps(dict(
        generated_at=stamp, source=SOURCE, aircraft=len(lives),
        lifecycles={k: dict(first=v["first"], last=v["last"], days=v["days"],
                            sites=dict(v["sites"]),
                            registrations=v["registrations"],
                            callsigns=dict(v["callsigns"].most_common(5)),
                            actypes=dict(v["actypes"].most_common(3)))
                    for k, v in lives.items()}), indent=1))
    (out / "inferred_events.json").write_text(json.dumps(dict(
        generated_at=stamp, source=SOURCE, method=METHOD,
        note="Inferred from ADS-B evidence; not verified ground truth.",
        events=events), indent=1))
    (out / "reconciliation.json").write_text(json.dumps(dict(
        generated_at=stamp, reference="phils deliveries.json (trade press, verified)",
        summary=rec), indent=1))
    print(f"lifecycle: {len(lives)} aircraft, {len(events)} inferred events")
    print(json.dumps(rec, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
