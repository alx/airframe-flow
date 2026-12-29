"""Enrich rendered builds. Only the delayed edition supplies download tables."""
import calendar
import csv
import hashlib
import json
import re
import statistics
import sys
from datetime import UTC, date, datetime, timedelta
from html import escape
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

if __package__:
    from .event_diff import changes
else:
    from event_diff import changes

SOURCE = "https://www.aerotime.aero/articles/airbus-aircraft-deliveries-orders-october-2026"
GLOBAL = {f"2026-{i:02}": n for i, n in enumerate(
    [19, 35, 60, 67, 81, 89, 67, 57, 72, 74], 1)}
GUIDE = "https://github.com/alx/airframe-flow/blob/main/docs/data-access.md"
LEG = pa.schema([(k, pa.string()) for k in (
    "leg_id", "date", "icao", "registration", "actype", "dep_airport",
    "arr_airport", "quality")] + [("dep_ts", pa.float64()), ("arr_ts", pa.float64())])


def load(path):
    return json.loads(path.read_text())


def save(path, data):
    path.write_text(json.dumps(data, sort_keys=True, allow_nan=False, indent=2) + "\n")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def comparison(series, industrial):
    tests = dict(zip(series["dates"], series["test_flight_candidates"], strict=True))
    days = {row["date"]: row for row in industrial["daily"]}
    rows = []
    for month, deliveries in GLOBAL.items():
        first = date.fromisoformat(month + "-01")
        length = calendar.monthrange(first.year, first.month)[1]
        dates = [(first + timedelta(days=i)).isoformat() for i in range(-30, length)]
        sample = dates[30:]
        valid = all(tests.get(d) is not None for d in sample)
        full = all(days.get(d, {}).get("coverage") == "full" for d in dates)
        exits = full and all(days[d]["exits"] is not None for d in sample)
        rows.append(dict(month=month, deliveries=deliveries,
                         candidate_days=sum(tests[d] for d in sample) if valid else None,
                         exits=sum(days[d]["exits"] for d in sample) if exits else None))
    stats = {}
    for key in ("candidate_days", "exits"):
        pairs = [(r[key], r["deliveries"]) for r in rows if r[key] is not None]
        r = None
        if len(pairs) >= 6 and all(len(set(col)) > 1 for col in zip(*pairs)):
            r = round(statistics.correlation(*zip(*pairs)), 3)
        stats[key] = dict(n=len(pairs), pearson_r=r)
    return dict(months=rows, statistics=stats, source=SOURCE)


def render(result):
    def cell(value):
        return "—" if value is None else str(value)

    rows = "".join("<tr>" + "".join(f"<td>{cell(v)}</td>" for v in row.values())
                   + "</tr>" for row in result["months"])
    scores = " · ".join(f'{label} (n={s["n"]}, r={cell(s["pearson_r"])})'
                        for label, s in zip(("Candidate days", "Exits"),
                                            result["statistics"].values(), strict=True))
    return f"""<details><summary>How closely did Toulouse activity track Airbus deliveries?</summary>
<p>January–October 2026 · {scores}</p>
<div style="overflow:auto"><table><thead><tr><th>Month</th><th>Airbus worldwide</th>
<th>Test aircraft-days</th><th>Exit events</th></tr></thead><tbody>{rows}</tbody></table></div>
<p><a href="{SOURCE}">Reported worldwide deliveries</a> cover all Airbus sites.
Toulouse counts include repeat tests and departures that may later return.
We use complete months and require full leg coverage including 30 prior days for exits.
Dashes indicate missing support or an undefined correlation. Pearson r needs six
varying monthly pairs here. Revised history, seasonality and site mix limit interpretation.
This comparison cannot establish delivery accuracy or predictive value.</p></details>"""


def events(data, industrial, allowed):
    records = {}
    with (data / "downloads/events.csv").open(newline="") as stream:
        for row in csv.DictReader(stream):
            if row["event_type"] == "first_observation" and row["registration"].startswith(("F-WW", "F-WZ")):
                key = f'first/{row["date"]}/{row["icao"]}'
                records[key] = dict(date=row["date"], icao=row["icao"],
                                    registration=row["registration"], kind="first_observation")
    for aircraft in industrial["aircraft"]:
        for leg in aircraft["events"]:
            if leg["origin"] == "LFBO" and leg["destination"] not in (None, "", "LFBO"):
                records["exit/" + leg["leg_id"]] = dict(date=leg["date"], icao=leg["icao"],
                                                       kind="candidate_exit")
    if any(row["date"] not in allowed for row in records.values()):
        raise ValueError("event outside public series")
    return records


def write_legs(api, allowed, cutoff):
    levels = load(api / "coverage.json")
    with pq.ParquetWriter(api / "legs.parquet", LEG, compression="zstd") as writer:
        for stamp in sorted(levels):
            if date.fromisoformat(stamp).isoformat() != stamp or stamp >= cutoff:
                raise ValueError("invalid or embargoed leg date")
            part = api / "movements" / (stamp + ".parquet")
            table = pq.read_table(part, columns=LEG.names).cast(LEG)
            if table.num_rows and (stamp not in allowed or set(table["date"].to_pylist()) != {stamp}):
                raise ValueError("leg outside public series")
            if any(t is not None and datetime.fromtimestamp(t, UTC).date().isoformat() >= cutoff
                   for key in ("dep_ts", "arr_ts") for t in table[key].to_pylist()):
                raise ValueError("embargoed overnight endpoint")
            writer.write_table(table)


def event_delta(api, previous, cutoff):
    current = load(api / "events.json")
    old = load(previous) if previous.is_file() else {}
    # Never reintroduce a withdrawn or embargoed vintage on rollback.
    baseline = previous.is_file() and all(
        date.fromisoformat(row["date"]).isoformat() < cutoff for row in old.values())
    save(api / "event-diff.json", {
        "base_sha256": digest(previous) if baseline else None,
        "current_sha256": digest(api / "events.json"),
        "changes": list(changes(old, current)) if baseline else [],
    })


def downloads(site, daily, industrial, result):
    data, api = site / "data", site / "api/v1"
    meta = daily["meta"]
    manifest = load(api / "manifest.json")
    cutoff = meta["cutoff"]
    dates = daily["dates"]
    if (any(x != "public" for x in (meta["tier"], industrial["tier"], manifest["tier"]))
            or not cutoff or cutoff > (datetime.now(UTC).date() - timedelta(days=7)).isoformat()
            or not dates or dates != sorted(set(dates)) or max(dates) >= cutoff
            or industrial["as_of"] >= cutoff):
        raise ValueError("unverified delayed edition")
    allowed = set(dates)
    write_legs(api, allowed, cutoff)
    names = ["legs.parquet"]
    if result:
        save(api / "backtest.json", result)
        save(api / "events.json", events(data, industrial, allowed))
        previous = site.parents[2] / "data/manifests/last-public-events.json"
        event_delta(api, previous, cutoff)
        names.extend(["backtest.json", "events.json", "event-diff.json"])
    hashes = {name: digest(api / name) for name in names}
    save(api / "latest.json", dict(schema_version=1, site=site.name, tier="public",
         cutoff=cutoff, freshness=load(data / "coverage.json")["freshness"],
         attribution=industrial["attribution"], sha256=hashes,
         upstream_revision=manifest["revision"]))
    manifest["sha256"].update(hashes)
    manifest["sha256"]["latest.json"] = digest(api / "latest.json")
    save(api / "manifest.json", manifest)


def insert(path, body):
    html = path.read_text()
    marker = re.search(r"<main\b[^>]*>", html)
    if not marker:
        raise ValueError(f"missing main in {path}")
    block = ('<aside aria-label="Data coverage" style="max-width:72rem;margin:1rem auto;'
             'padding:.75rem 1rem;border-left:3px solid currentColor;font-size:.9rem">'
             + body + f'<a href="{GUIDE}">Data use and licensing</a></aside>')
    path.write_text(html[:marker.end()] + block + html[marker.end():])


def build(root):
    summaries = []
    for path in sorted(root.glob("*/data/daily.json")):
        site = path.parent.parent
        data = path.parent
        daily = load(path)
        if daily["meta"]["tier"] != root.name:
            raise ValueError("mixed editions")
        status = load(data / "coverage.json")["freshness"]
        pct = status["coverage_pct"]
        coverage = "unknown" if pct is None else f"{pct}%"
        observed = escape(status["last_observed"] or "unknown")
        label = (f'<strong>{escape(site.name.title())}</strong> · Last observed {observed} UTC'
                 f' · Archive coverage {coverage} · Receiver gaps {escape(status["receiver_gap"])}')
        missing = status.get("missing_archive_days")
        if missing:
            label += f" · {len(missing)} unprocessed archive days"
        if root.name == "public":
            label += " · 7-day delay"
        summaries.append(f'<div><a href="{escape(site.name)}/">{label}</a></div>')
        industrial = load(data / "industrial.json")
        result = comparison(daily, industrial) if site.name == "toulouse" else None
        if root.name == "public":
            downloads(site, daily, industrial, result)
            label += ' · <a href="api/v1/latest.json">API v1</a>'
        insert(site / "index.html", "<div>" + label + "</div>" + (render(result) if result else ""))
    if not summaries:
        raise ValueError("no published sites")
    insert(root / "index.html", "".join(summaries))


if __name__ == "__main__":
    build(Path(sys.argv[1]))
