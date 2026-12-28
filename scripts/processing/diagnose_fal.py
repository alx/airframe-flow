"""Compare unfiltered adsb.lol positions with industrial retention for one UTC day."""
import argparse
from collections import Counter
from datetime import date
import fcntl
from pathlib import Path
import tempfile

import polars as pl

import assembly
import fleet_sync as fleet
import industrial_scope
import ingest_day

PHASES = assembly.REGISTRY["phases"]
DEFAULTS = [*PHASES["3"], *PHASES["5"], "LFBO"]


def summarize(site, points, day):
    audit = assembly.audit(site, points, day)
    matches = audit.pop("type_matches")
    airborne = audit.pop("airborne_type_matches", [])  # pyright: ignore[reportGeneralTypeIssues]
    return dict(audit, positions=points.height, addresses=points["icao"].n_unique(),
                programme_departures=len({m["hex"] for m in matches}),
                airborne_programme_departures=len({m["hex"] for m in airborne}))


def diagnose(code, day, daily, points):
    site = assembly.AIRPORTS[code]
    _, retained = industrial_scope.select(daily, points, code)
    before = summarize(site, points, day)
    after = summarize(site, retained, day)

    near = points.filter(pl.col("dist_km") <= 9.26)
    local = near.filter(
        ~pl.col("actype").fill_null("").is_in(["TWR", "GRND"])
        & ((pl.col("on_ground") & (pl.col("dist_km") <= 3.704))
           | (~pl.col("on_ground")
              & (pl.col("alt_ft") - site["elevation_ft"]).is_between(-300, 1500))))
    fresh = local.filter((pl.col("source") == "adsb_icao") & ~pl.col("stale"))
    programme = fresh.filter(pl.col("actype").is_in(list(assembly.programmes(site, day))))
    dropped = programme.join(retained.select("icao").unique(), on="icao", how="anti")
    prefixes = dropped_prefixes(dropped)

    findings = []
    if not before["positions"]:
        findings.append("Empty parser circle. Check the control, archive and centre.")
    elif not near.height:
        findings.append("Positions only outside 5 NM. Check local coverage and centre.")
    elif not local.height:
        findings.append("No qualifying ground or low fixes. Check altitude and distance.")
    elif not fresh.height:
        findings.append("Local fixes fail source or freshness checks.")
    else:
        if not before["ground"]:
            if before.get("airborne_departures"):
                findings.append(
                    "No fresh ground fixes within 2 NM; airborne-inferred departures only "
                    "(confidence airborne_inferred).")
            else:
                findings.append("No fresh ground fixes within 2 NM. Departures need ground.")
        elif not before["departures"]:
            findings.append("Check ground-to-climb timing, speed and vertical rate.")
        if not programme.height:
            findings.append("Check missing types, programme codes and effective dates.")
        elif not before["programme_departures"]:
            findings.append("Local programme types lack qualifying departure sequences.")
        if dropped.height:
            findings.append("Review excluded programme types and callsigns against labels.")
        if before["programme_departures"] > after["programme_departures"]:
            findings.append("Industrial selection removed qualifying type departures.")
    return dict(airport=code, refill=site.get("refill", True),
                refill_reason=site.get("refill_reason"), before=before, after=after,
                within_5nm=near.height, local_positions=local.height,
                local_sources=dict(Counter(local["source"].fill_null("(unknown)"))),
                local_stale=local["stale"].sum(), fresh_direct_local=fresh.height,
                fresh_local_missing_type=fresh["actype"].fill_null("").eq("").sum(),
                programme_addresses=programme["icao"].n_unique(),
                excluded_programme_addresses=dropped["icao"].n_unique(),
                excluded_prefixes=prefixes, findings=findings)


def dropped_prefixes(frame):
    """Count each address once per observed prefix, including missing callsigns."""
    pairs = {(addr, (cs or "").strip().upper()[:3] or "(blank)")
             for addr, cs in frame.select("icao", "callsign").unique().iter_rows()}
    counts = Counter(prefix for _, prefix in pairs)
    return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:10])


def run(day, codes, raw, release):
    ds = day.isoformat()
    parser = ingest_day._parser_path(fleet.ROOT, print)
    reports = []
    with tempfile.TemporaryDirectory(dir=fleet.DATA, prefix="fal-") as work:
        tmp = Path(work)
        if raw is None:
            fleet.check_space(ds, release)
            raw = fleet.download(tmp, ds, release)
        for code in codes:
            print(f"{ds} {code} parsing...", flush=True)
            with tempfile.TemporaryDirectory(dir=tmp) as stage:
                pair = fleet.parse(parser, raw, Path(stage), code, 30, ds)
                report = diagnose(code, day, *map(pl.read_parquet, pair))
            reports.append(report)
            for finding in report["findings"]:
                print(f"  {finding}", flush=True)
    return dict(date=ds, radius_km=30, pod=release["preferred_pod"] if release else None,
                anomaly=release.get("anomaly") if release else None, airports=reports)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--date", type=date.fromisoformat, required=True, help="YYYY-MM-DD UTC")
    source = cli.add_mutually_exclusive_group(required=True)
    source.add_argument("--raw", type=Path, help="existing extracted directory for this date")
    source.add_argument("--download", action="store_true", help="fetch one multi-GB release")
    cli.add_argument("--airports", nargs="+", choices=assembly.AIRPORTS, default=DEFAULTS)
    args = cli.parse_args()
    ds = args.date.isoformat()
    release = None
    if args.download:
        inventory = fleet.MANIFESTS / fleet.inventory_name(args.date.year)
        if not inventory.is_file():
            cli.error(f"Missing {inventory}. Run discover_releases.py --year {args.date.year} --fresh")
        release = fleet.inventory(args.date, args.date).get(ds)
        if not release:
            cli.error(f"No production release in inventory for {ds}")
    elif not args.raw.is_dir():
        cli.error("--raw must point to an extracted archive directory")

    fleet.MANIFESTS.mkdir(parents=True, exist_ok=True)
    with (fleet.MANIFESTS / "backfill.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            cli.error("Backfill lock busy. Retry between publisher runs.")
        result = run(args.date, dict.fromkeys(args.airports), args.raw, release)
        path = fleet.STORE / "diagnostics" / f"{ds}.json"
        fleet.write(path, result)
        print("ICAO  refill  fixes30km  ground   low  departures  type deps (before -> kept)")
        for report in result["airports"]:
            a, b = report["before"], report["after"]
            print(f"{report['airport']}  {str(report['refill']):6}  {a['positions']:9}  "
                  f"{a['ground']:6}  {a['low']:4}  {a['departures']:10}  "
                  f"{a['programme_departures']:9} -> {b['programme_departures']}")
        print(f"Report saved to {path}")


if __name__ == "__main__":
    main()
