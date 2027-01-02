"""Reconcile industrial Parquet observations locally without running the flight parser."""
import argparse
import fcntl
import json
import sqlite3
import sys
import tempfile
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import airframes
import msn_sources as sources
import siteconfig

ROOT = airframes.ROOT
STORE = ROOT / "data/assembly/msn"
LOCK = ROOT / "data/manifests/backfill.lock"


def airports():
    active = {s.icao: (s.id, s.daily) for s in map(siteconfig.load_site, siteconfig.site_ids())}
    config = json.loads((ROOT / "config/assembly.json").read_text())
    for code, spec in config["airports"].items():
        if spec.get("refill") is not False:
            name, folder = active.get(code, ("hamburg" if code == "EDHI" else code.lower(),
                                             ROOT / "data/assembly" / code / "daily"))
            yield name, code, folder


def observations(code, folder):
    # Work one day at a time, including old pre-industrial partitions without
    # writing to either the ingestion directory or the publisher's build view.
    import industrial_scope
    import polars as pl
    for path in sorted(folder.glob("????-??-??.parquet")):
        frame = pl.read_parquet(path)
        if frame.height and set(map(str, frame["date"])) != {path.stem}:
            raise ValueError(f"Incorrect observation day in {path}")
        if industrial_scope.SCOPE not in frame.columns:
            points = path.with_suffix(".points.parquet")
            fixes = pl.read_parquet(points) if points.exists() else None
            frame, _ = industrial_scope.select(frame, fixes, code)
        cols = ["date", "icao", "registration", "callsign", "callsigns"]
        yield from frame.select([k for k in cols if k in frame.columns]).iter_rows(named=True)


def refresh(args, today):
    asof = args.as_of or today
    if datetime.strptime(asof, "%Y-%m-%d").date().isoformat() != asof or asof > today:
        raise ValueError("Invalid snapshot date")
    if bool(args.faa) != bool(args.as_of):
        raise ValueError("Use --as-of YYYY-MM-DD only with a local --faa ZIP")
    if args.faa or args.refresh:
        sources.cache(STORE / f"faa-{asof}.jsonl", lambda p: sources.faa(p, asof),
                      sources.FAA, args.faa)
    if args.opensky or args.refresh:
        try:
            sources.cache(STORE / "opensky.jsonl", sources.opensky, sources.SKY, args.opensky)
        except (OSError, ValueError, StopIteration) as error:
            if args.opensky:
                raise
            print(f"WARNING: OpenSky unavailable (review only): {error}", file=sys.stderr)


def metadata(pairs, today):
    evidence, review, provenance = [], [], {}
    prior = {}
    for path in sorted(STORE.glob("*.jsonl")):
        if path.name != "opensky.jsonl" and not path.name.startswith("faa-"):
            continue
        with path.open() as stream:
            provenance[path.name] = json.loads(next(stream))
            for line in stream:
                item = json.loads(line)
                pair = item["icao"], item["registration"]
                if pair not in pairs:
                    continue
                if path.name == "opensky.jsonl":
                    review.append((*pair, *airframes.key(item)))
                    continue
                # Preserve the earliest known-on for each covered interval.
                token = (*pair, *airframes.key(item), item["valid_from"])
                previous = prior.get(token)
                if previous and previous >= item["valid_to"]:
                    continue
                prior[token] = item["valid_to"]
                if previous:
                    item["valid_from"] = (date.fromisoformat(previous) + timedelta(days=1)).isoformat()
                if any(item["valid_from"] <= d <= item["valid_to"] for d in pairs[pair]):
                    evidence.append(item)
    for path in sorted((STORE / "imports").glob("*.csv")):
        evidence.extend(r for r in sources.supplied(path, today)
                        if (r["icao"], r["registration"]) in pairs)
    return evidence, review, provenance


def snapshot(path, sites, references, feed, evidence, review, provenance, today):
    db = sqlite3.connect(path)
    try:
        baseline, joined, conflicts = [], [], set()
        for site, rows in sites.items():
            baseline.extend(airframes.reconcile(site, rows, references, feed))
            joined.extend(airframes.reconcile(site, rows, references + evidence,
                                              feed, conflicts=conflicts))
        before = airframes.rebuild(db, baseline)
        history = airframes.rebuild(db, joined, conflicts)
        old = {r[:2] for r in before}
        keys = {r[:2] for r in history}
        resolved = {(r[3], r[2], r[4]) for r in history}
        db.executescript("""
            CREATE TABLE evidence(payload TEXT PRIMARY KEY);
            CREATE TABLE review(icao TEXT, registration TEXT, manufacturer TEXT, msn TEXT,
                                source TEXT DEFAULT 'OpenSky', confidence TEXT DEFAULT 'candidate',
                                PRIMARY KEY(icao,registration,manufacturer,msn));
            CREATE TABLE conflicts(site TEXT, day TEXT, icao TEXT);
            CREATE TABLE unresolved(site TEXT, day TEXT, icao TEXT, registration TEXT);
            CREATE TABLE sources(name TEXT PRIMARY KEY, metadata TEXT);
            CREATE VIEW alias_changes AS
                WITH aliases AS (
                    SELECT DISTINCT manufacturer, msn, day, icao, registration
                    FROM history WHERE registration != ''
                ), unique_days AS (
                    SELECT * FROM aliases GROUP BY manufacturer, msn, day HAVING count(*)=1
                ), changes AS (
                    SELECT *, lag(icao) OVER w previous_icao,
                           lag(registration) OVER w previous_registration
                    FROM unique_days WINDOW w AS (PARTITION BY manufacturer, msn ORDER BY day)
                )
                SELECT * FROM changes WHERE icao != previous_icao
                                          OR registration != previous_registration;
        """)
        db.executemany("INSERT OR IGNORE INTO evidence VALUES (?)",
                       [(json.dumps(r, sort_keys=True),) for r in evidence])
        db.executemany("INSERT OR IGNORE INTO review(icao,registration,manufacturer,msn) VALUES (?,?,?,?)", review)
        db.executemany("INSERT INTO conflicts VALUES (?,?,?)", sorted(conflicts))
        db.executemany("INSERT INTO sources VALUES (?,?)",
                       [(name, json.dumps(meta)) for name, meta in provenance.items()])
        stats = {}
        for site, rows in sites.items():
            seen = {(site, str(r["date"]), r["icao"].lower(), r.get("registration") or "")
                    for r in rows if r.get("icao")}
            missing = [row for row in seen if row[:3] not in resolved]
            db.executemany("INSERT INTO unresolved VALUES (?,?,?,?)", missing)
            stats[site] = dict(observed=len(seen), unresolved=len(missing),
                               matched=len(seen)-len(missing))
        # A change in the observed registration is a lead, not a confirmed handover.
        db.execute("""CREATE TABLE delivery_reports(
            manufacturer TEXT, msn TEXT, day TEXT, site TEXT, source TEXT,
            PRIMARY KEY(manufacturer, msn, day, site, source))""")
        for r in feed.get("deliveries", []):
            if not r.get("source_url") or not r.get("date") or not r.get("site"):
                continue
            make = r.get("manufacturer")
            if not make and r["site"] in {"toulouse", "mirabel", "mobile", "hamburg"}:
                make = "Airbus"
            k = airframes.key(dict(r, manufacturer=make))
            if k in keys and r["date"] <= today:
                db.execute("INSERT OR IGNORE INTO delivery_reports VALUES (?,?,?,?,?)",
                           (*k, r["date"], r["site"], r["source_url"]))
        # Count distinct aircraft per source rather than multiplying by callsigns.
        counts = defaultdict(set)
        for row in history:
            counts[row[7]].add(row[:2])
        report = dict(as_of=today, sites=stats,
                      reported_deliveries=db.execute("SELECT COUNT(*) FROM delivery_reports").fetchone()[0],
                      before=len(old), after=len(keys), added=len(keys-old),
                      removed=len(old-keys), conflicts=len(conflicts),
                      airframes_by_source={k: len(v) for k, v in counts.items()},
                      opensky_candidates=db.execute("SELECT COUNT(*) FROM review").fetchone()[0],
                      alias_changes=db.execute("SELECT COUNT(*) FROM alias_changes").fetchone()[0],
                      snapshots=sorted(provenance), evidence=len(evidence))
        db.execute("CREATE TABLE summary(report TEXT)")
        db.execute("INSERT INTO summary VALUES (?)", (json.dumps(report),))
        db.commit()
        if db.execute("PRAGMA integrity_check").fetchone() != ("ok",) or db.execute(
                "PRAGMA foreign_key_check").fetchone():
            raise ValueError("Invalid identity database")
        return report
    finally:
        db.close()


def run(args):
    today = datetime.now(timezone.utc).date().isoformat()
    STORE.mkdir(parents=True, exist_ok=True)
    refresh(args, today)
    sites = {}
    pairs = defaultdict(set)
    for name, code, folder in airports():
        rows = list(observations(code, folder))
        sites[name] = rows
        print(f"{code}: {len(rows)} industrial observations", flush=True)
        for row in rows:
            if row.get("icao") and row.get("registration"):
                pairs[row["icao"].lower(), row["registration"].strip().upper()].add(str(row["date"]))
    if not any(sites.values()):
        raise ValueError("No industrial data. Check the publisher checkout and refill.")
    evidence, review, provenance = metadata(pairs, today)
    manual = json.loads((ROOT / "data/reference/identity.json").read_text())["aircraft"]
    phils = ROOT / "data/reference/phils/deliveries.json"
    feed = json.loads(phils.read_text()) if phils.exists() else {}
    if not feed and (STORE / "current.sqlite").exists():
        raise ValueError("Missing Phil's reference feed, retaining installed database")
    if not feed:
        print("WARNING: No Phil's feed loaded", file=sys.stderr)
    with tempfile.TemporaryDirectory(dir=STORE) as temp:
        path = Path(temp) / "msn.sqlite"
        report = snapshot(path, sites, manual, feed, evidence, review, provenance, today)
        print(json.dumps(report, indent=2))
        if not report["after"]:
            raise ValueError("Zero resolved serials, refusing to replace the database")
        if args.apply:
            path.replace(STORE / "current.sqlite")
            summary = Path(temp) / "report.json"
            summary.write_text(json.dumps(report, indent=2) + "\n")
            summary.replace(STORE / "report.json")
            print("MSN_REFILL_COMPLETE")
        else:
            print("Preview only. Use --apply to install this database.")


def verify():
    path = STORE / "current.sqlite"
    with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db:
        report = json.loads(db.execute("SELECT report FROM summary").fetchone()[0])
        if (db.execute("PRAGMA integrity_check").fetchone() != ("ok",)
                or db.execute("PRAGMA foreign_key_check").fetchone()
                or db.execute("SELECT COUNT(*) FROM airframe").fetchone()[0] != report["after"]
                or not report["after"]
                or db.execute("""SELECT 1 FROM history GROUP BY day, icao
                                 HAVING count(DISTINCT manufacturer || ':' || msn)>1""").fetchone()
                or json.loads((STORE / "report.json").read_text()) != report):
            raise ValueError("Invalid or inconsistent MSN snapshot")
        print(json.dumps(report, indent=2))
        print("MSN_VERIFIED")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true", help="Download FAA and optional OpenSky metadata")
    parser.add_argument("--faa", type=Path, help="Local FAA ZIP instead of download")
    parser.add_argument("--as-of", help="Local FAA snapshot date")
    parser.add_argument("--opensky", type=Path, help="OpenSky aircraft metadata CSV")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    with LOCK.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("Busy: fleet ingestion or another MSN pass holds backfill.lock", file=sys.stderr)
            raise SystemExit(3)
        if args.verify:
            verify()
        else:
            run(args)


if __name__ == "__main__":
    main()
