"""Resolve dated observations to serials without treating a hex as permanent."""
import csv
import json
import re
import sqlite3
from collections import defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS airframe (
    manufacturer TEXT COLLATE NOCASE, msn TEXT,
    PRIMARY KEY (manufacturer, msn)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS history (
    manufacturer TEXT COLLATE NOCASE, msn TEXT, day TEXT, site TEXT,
    icao TEXT, registration TEXT, callsign TEXT, source TEXT,
    PRIMARY KEY (manufacturer, msn, day, site, icao, registration, callsign, source),
    FOREIGN KEY (manufacturer, msn) REFERENCES airframe
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS by_address ON history(icao, day);
CREATE INDEX IF NOT EXISTS by_registration ON history(registration, day);
CREATE INDEX IF NOT EXISTS by_callsign ON history(callsign, day);
"""


def visible(day, cutoff):
    return bool(day and date.fromisoformat(day).isoformat() == day
                and (not cutoff or day < cutoff))


def key(row):
    make = str(row.get("manufacturer") or "").strip().lower()
    serial = str(row.get("msn") or "").strip().upper()
    if (re.fullmatch("[a-z][a-z0-9-]*", make)
            and re.fullmatch("[A-Z0-9]+(?:-[A-Z0-9]+)*", serial)
            and serial not in {"UNKNOWN", "NONE", "TBD", "NA"}):
        if serial.isdigit():
            serial = serial.lstrip("0")
        if serial:
            return make, serial


def daily_rows(directory, cutoff):
    import duckdb

    files = sorted(str(p) for p in directory.glob("????-??-??.parquet")
                   if visible(p.stem, cutoff))
    if not files:
        return
    with duckdb.connect() as con:
        days = con.read_parquet(files, union_by_name=True)
        fields = "date, icao, registration, callsign"
        if "callsigns" in days.columns:
            fields += ", callsigns"
        yield from (dict(zip(fields.split(", "), row, strict=True))
                    for row in days.project(fields).fetchall())


def legacy_rows(data):
    events = data / "downloads/events.csv"
    if events.exists():
        with events.open(newline="", encoding="utf-8") as handle:
            yield from csv.DictReader(handle)
    elif (data / "events.json").exists():
        yield from json.loads((data / "events.json").read_text())["events"]


def registry_references(database):
    """Only filtered evidence, never review candidates or the full registry."""
    if not database.is_file():
        return []
    db = sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)
    try:
        return [json.loads(row[0]) for row in db.execute("SELECT payload FROM evidence")]
    finally:
        db.close()


def reported_type(row):
    """Read the type next to this registration, including multi-aircraft articles."""
    text = row.get("text") or ""
    reg = row.get("registration")
    types = r"\b(A(?:220|318|319|320|321|330|350))\b"
    if reg:
        match = re.search(types + r"(?:-\w+)?(?:\s*\([A-Z]+\))?(?:’s)?\s+" +
                          re.escape(reg) + r"(?=\s+\()", text)
        if match:
            return match[1]
    matches = set(re.findall(types, text))
    return next(iter(matches)) if len(matches) == 1 else None


def reviewed_feed(feed, cutoff=None):
    """Quarantine incompatible Airbus serials before either reconciliation or fitting."""
    groups = ("first_flights", "deliveries")
    rows = {g: [r for r in feed.get(g, []) if visible(r.get("date"), cutoff)] for g in groups}
    # Reviewed erratum: the OD-MEH first-flight article repeats OD-XLR's MSN.
    # Require the later OD-MEH record inside this edition before assigning 2136.
    confirmed = any((r.get("site"), r.get("registration"), r.get("msn"), r.get("date"),
                     reported_type(r)) == ("toulouse", "OD-MEH", "2136", "2026-12-11", "A330")
                    for r in rows["deliveries"])
    clean = []
    for r in rows["first_flights"]:
        if (r.get("site"), r.get("msn"), r.get("date"), r.get("registration"),
                r.get("test_registration"), reported_type(r)) == (
                "toulouse", "13085", "2026-10-15", "OD-MEH", "F-WWYZ", "A330"):
            if not confirmed:
                continue
            r = dict(r, msn="2136", original_msn="13085")
        clean.append(r)
    rows["first_flights"] = clean
    types = defaultdict(set)
    for group in groups:
        for r in rows[group]:
            if (r.get("manufacturer") or "Airbus").lower() == "airbus":
                model = reported_type(r)
                if model and r.get("msn"):
                    types[str(r["msn"]).lstrip("0")].add(model)
    blocked = {m for m, values in types.items() if len(values) > 1}
    for group in groups:
        rows[group] = [r for r in rows[group] if (r.get("manufacturer") or "Airbus").lower() != "airbus"
                       or str(r.get("msn")).lstrip("0") not in blocked]
    return dict(feed, **rows, conflicting_msns=sorted(blocked))


def resolve(site, data, observations, references):
    doc = json.loads((data / "aircraft.json").read_text())
    meta = doc.get("meta", {})
    cutoff = meta.get("cutoff")
    addresses = {r["icao"].lower() for r in doc["aircraft"] if r.get("icao")}
    path = data / "reference/phils/deliveries.json"
    feed = json.loads(path.read_text()) if path.exists() else {}
    yield from reconcile(site, observations, references, feed, addresses, cutoff)


def reconcile(site, observations, references, feed, addresses=None, cutoff=None, conflicts=None):
    overlays = defaultdict(list)
    for r in references:
        if key(r) and r.get("source") and visible(r.get("known_on"), cutoff):
            overlays[r["icao"].lower()].append(r)

    evidence = defaultdict(set)
    if feed:
        feed = reviewed_feed(feed, cutoff)
        for group in ("first_flights", "deliveries"):
            for r in feed.get(group, []):
                if r.get("site") != site or not visible(r.get("date"), cutoff):
                    continue
                # The fleet-news parser covers Airbus assembly sites only.
                make = r.get("manufacturer")
                if not make and site in {"toulouse", "mirabel", "mobile", "hamburg"}:
                    make = "Airbus"
                identity = key(dict(r, manufacturer=make))
                if not identity or not r.get("source_url"):
                    continue
                for field in ("registration", "test_registration"):
                    reg = r.get(field)
                    if reg and "*" not in reg:
                        evidence[r["date"], reg.strip().upper()].add(
                            (identity, r["source_url"]))

    by_day = defaultdict(list)
    owners = defaultdict(set)
    for row in observations:
        day = str(row.get("date") or "")
        addr = (row.get("icao") or "").lower()
        if (addresses is not None and addr not in addresses) or not re.fullmatch("[a-f0-9]{6}", addr):
            continue
        if not visible(day, cutoff):
            continue
        reg = (row.get("registration") or "").strip().upper()
        calls = "|".join(row.get(k) or "" for k in ("callsign", "callsigns"))
        by_day[day, addr].append((reg, calls))
        if reg:
            owners[day, reg].add(addr)

    for (day, addr), rows in by_day.items():
        regs = {reg for reg, _ in rows if reg}
        if len(regs) > 1:
            if conflicts is not None:
                conflicts.add((site, day, addr))
            continue
        reg = next(iter(regs), "")
        matches = set()
        if reg and len(owners[day, reg]) == 1:
            matches.update(evidence[day, reg])
        active = [r for r in overlays[addr]
                  if (not r.get("requires_pair") or
                      (reg == r["registration"] and len(owners[day, reg]) == 1))
                  and (r.get("valid_from") or r["known_on"]) <= day
                  <= (r.get("valid_to") or r["known_on"])]
        regs.update(r["registration"].upper() for r in active if r.get("registration"))
        matches.update((key(r), r["source"]) for r in active)
        if not matches:
            continue
        if len(regs) > 1 or len({k for k, _ in matches}) != 1:
            if conflicts is not None:
                conflicts.add((site, day, addr))
            continue
        calls = {c.strip().upper() for _, raw in rows for c in raw.split("|") if c.strip()}
        for identity, source in matches:
            for call in calls or {""}:
                yield (*identity, day, site, addr, next(iter(regs), ""), call, source)


def rebuild(db, rows, conflicts=None):
    """Replace a tier snapshot atomically. Reject cross-site address conflicts."""
    db.executescript(SCHEMA)
    with db:
        db.execute("DELETE FROM history")
        db.execute("DELETE FROM airframe")
        grouped = defaultdict(set)
        for row in rows:
            grouped[row[2], row[4]].add(row)
        for batch in grouped.values():
            keys = {r[:2] for r in batch}
            if conflicts is not None and len(keys) > 1:
                conflicts.update((r[3], r[2], r[4]) for r in batch)
            if len(keys) == 1:
                db.executemany("INSERT OR IGNORE INTO airframe VALUES (?,?)", keys)
                db.executemany("INSERT INTO history VALUES (?,?,?,?,?,?,?,?)", batch)
    return db.execute("SELECT * FROM history ORDER BY 1,2,3 DESC,4,5,6,7,8").fetchall()
