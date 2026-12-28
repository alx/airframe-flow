"""Private first-of-month ADS-B Exchange evaluation for Boeing assembly airports."""
import argparse
from collections import Counter
import csv
from datetime import date, datetime, timezone
import gzip
import json
from pathlib import Path
import re
import subprocess
import tempfile

import polars as pl

import assembly
import diagnose_fal
import fleet_sync as fleet
import industrial_scope
import ingest_day

CODES = tuple(assembly.REGISTRY["phases"]["3"])
BASE = "https://sample-data.adsbexchange.com"
ROOT = fleet.STORE / "adsbx"


def cached(path, url, offline, read):
    if path.exists():
        return read(path)
    if offline:
        raise FileNotFoundError(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        part = Path(tmp.name)
    try:
        subprocess.run(["curl", "--fail", "--silent", "--show-error", "--location",
                        "--proto", "=https", "--retry", "2", "--max-time", "180",
                        "--output", part, url], check=True)
        result = read(part)
        part.replace(path)
        return result
    finally:
        part.unlink(missing_ok=True)


def operations(path, day):
    totals = Counter()
    events = []
    with gzip.open(path, "rt", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not {"time", "airport", "icao", "operation", "flight", "ac_type"} <= set(reader.fieldnames or []):
            raise ValueError("Unexpected operations schema")
        for r in reader:
            if not r["time"].startswith(f"{day} "):
                raise ValueError(f"Unexpected operations date for {day}")
            code = r["airport"]
            if code not in CODES or r["operation"] != "takeoff":
                continue
            totals[code] += 1
            flight = r["flight"].strip().upper()
            if flight.startswith("BOE"):
                addr = r["icao"].lower()
                if not re.fullmatch("[0-9a-f]{6}", addr):
                    raise ValueError(f"Invalid ICAO address {addr!r}")
                events.append(dict(airport=code, time=r["time"], icao=addr,
                                   callsign=flight, actype=r["ac_type"] or None))
        if reader.line_num < 2:
            raise ValueError("Empty operations file")
    return totals, events


def trace(path, day, addr):
    data = path.read_bytes()
    if data.startswith(b"\x1f\x8b"):
        data = gzip.decompress(data)
    obj = json.loads(data)
    if (obj["icao"].lower() != addr or not obj["trace"]
            or datetime.fromtimestamp(obj["timestamp"], timezone.utc).date() != day):
        raise ValueError(f"Wrong or empty trace for {day} {addr}")
    return data


def evidence(day, event, points, kept):
    code = event["airport"]
    ts = datetime.fromisoformat(event["time"]).replace(tzinfo=timezone.utc).timestamp()
    window = points.filter((pl.col("icao") == event["icao"])
                           & (pl.col("ts_utc") - ts).abs().le(300))
    audit = assembly.audit(assembly.AIRPORTS[code], window, day)
    return dict(positions=window.height, ground=bool(audit["ground"]), low=bool(audit["low"]),
                departure=bool(audit["departures"]), programme=bool(audit["type_matches"]),
                airborne_departure=bool(audit.get("airborne_departures")),
                airborne_programme=bool(audit.get("airborne_type_matches")),
                retained_day=event["icao"] in kept)


def evaluate(day, events, raw, parser):
    """Compare the exact same aircraft and time windows across providers."""
    result = {}
    if not events:
        return result
    with tempfile.TemporaryDirectory(dir=ROOT) as folder:
        pairs = fleet.parse_fleet(parser, raw, Path(folder), dict.fromkeys(CODES, 30), str(day), 2)
        for code, pair in pairs.items():
            daily, points = map(pl.read_parquet, pair)
            group = [e for e in events if e["airport"] == code]
            ids = sorted({e["icao"] for e in group})
            daily = daily.filter(pl.col("icao").is_in(ids))
            points = points.filter(pl.col("icao").is_in(ids))
            report = diagnose_fal.diagnose(code, day, daily, points)
            kept, _ = industrial_scope.select(daily, points, code)
            retained = set(kept["icao"])
            result[code] = dict(diagnostic=report,
                                events=[dict(e, **evidence(day, e, points, retained)) for e in group])
    return result


def run(day, parser, offline=False, lol_raw=None):
    if day.day != 1:
        raise ValueError("Only first-of-month dates have free evaluation data")
    folder = ROOT / str(day)
    suffix = day.strftime("%Y/%m/%d")
    totals, events = cached(folder / "operations.csv.gz",
                            f"{BASE}/operations-ax-v2/{suffix}/operations.csv.gz",
                            offline, lambda p: operations(p, day))
    result = dict(date=str(day), scope="BOE takeoffs in ADS-B Exchange operations, +/-300s UTC",
                  takeoffs={c: totals[c] for c in CODES}, candidates=len(events))
    # Only feed validated, requested files to Rust, even after an interrupted run.
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        raw = Path(temp)
        for addr in sorted({e["icao"] for e in events}):
            name = f"trace_full_{addr}.json"
            data = cached(folder / "traces" / name, f"{BASE}/traces/{suffix}/{addr[-2:]}/{name}",
                          offline, lambda p: trace(p, day, addr))
            (raw / name).write_bytes(data)
        result["adsbx"] = evaluate(day, events, raw, parser)
        if lol_raw is not None and events:
            with tempfile.TemporaryDirectory(dir=folder) as tmp:
                subset = Path(tmp)
                for file in lol_raw.rglob("trace_full_*.json"):
                    if (raw / file.name).exists():
                        addr = file.stem.split("_")[-1]
                        (subset / file.name).write_bytes(trace(file, day, addr))
                if not any(subset.iterdir()):
                    raise ValueError("No matching adsb.lol files. Verify extracted directory/date")
                result["missing_lol_traces"] = sorted(p.name for p in raw.iterdir()
                                                       if not (subset / p.name).exists())
                result["adsblol"] = evaluate(day, events, subset, parser)
    out = folder / ("comparison.json" if lol_raw is not None else "report.json")
    fleet.write(out, result)
    print(out, len(events), "BOE takeoffs")
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--date", type=date.fromisoformat, nargs="+", required=True)
    cli.add_argument("--offline", action="store_true", help="require previously cached samples")
    cli.add_argument("--parser", type=Path, help="existing fleet trace_parser executable")
    cli.add_argument("--lol-raw", type=Path, help="same-day extracted adsb.lol directory")
    args = cli.parse_args()
    if args.lol_raw and (len(args.date) != 1 or not args.lol_raw.is_dir()):
        cli.error("--lol-raw requires one date and an existing directory")
    parser = args.parser or ingest_day._parser_path(fleet.ROOT, print)
    reports = [run(day, parser, args.offline, args.lol_raw) for day in dict.fromkeys(args.date)]
    print("Source    ICAO  BOE takeoffs  low  ground  departures  programme  "
          "airborne  air_prog  retained")
    for source in (["adsbx", "adsblol"] if args.lol_raw else ["adsbx"]):
        for code in CODES:
            rows = [event for report in reports
                    for event in report.get(source, {}).get(code, {}).get("events", [])]
            counts = [sum(e[key] for e in rows)
                      for key in ("low", "ground", "departure", "programme",
                                  "airborne_departure", "airborne_programme", "retained_day")]
            print(f"{source:9} {code} {len(rows):13} {counts[0]:4} {counts[1]:7} "
                  f"{counts[2]:11} {counts[3]:10} {counts[4]:9} {counts[5]:9} {counts[6]:9}")


if __name__ == "__main__":
    main()
