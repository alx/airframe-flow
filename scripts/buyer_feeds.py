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
    from .processing import assembly, siteconfig
else:
    from event_diff import changes
    from processing import assembly, siteconfig

BENCHMARKS = Path(__file__).resolve().parents[1] / "config/delivery-benchmarks.json"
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


def benchmark_for(site):
    # A site-wide count cannot be assigned to any one of several makers.
    if site.status != "published" or len(site.manufacturers) != 1:
        return None
    return load(BENCHMARKS).get(site.manufacturers[0])


def comparison(series, industrial, site):
    reference = benchmark_for(site)
    if not reference or not reference["monthly"]:
        return None
    tests = dict(zip(series["dates"], series["test_flight_candidates"], strict=True))
    days = {row["date"]: row for row in industrial["daily"]}
    rows = []
    for month, deliveries in sorted(reference["monthly"].items()):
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
    return dict(months=rows, statistics=stats, source=reference["source"],
                manufacturer=site.manufacturers[0], airport=site.icao, site=site.id)


def render(result):
    def cell(value):
        return "—" if value is None else str(value)

    rows = "".join("<tr>" + "".join(f"<td>{cell(v)}</td>" for v in row.values())
                   + "</tr>" for row in result["months"])
    scores = " · ".join(f'{label} (n={s["n"]}, r={cell(s["pearson_r"])})'
                        for label, s in zip(("Candidate days", "Exits"),
                                            result["statistics"].values(), strict=True))
    maker, airport = escape(result["manufacturer"]), escape(result["airport"])
    source = escape(result["source"])
    start, end = result["months"][0]["month"], result["months"][-1]["month"]
    return f"""<details><summary>How closely did {airport} activity track {maker} deliveries?</summary>
<p>{start} to {end} · {scores}</p>
<div style="overflow:auto"><table><thead><tr><th>Month</th><th>{maker} worldwide</th>
<th>Test aircraft-days</th><th>Exit events</th></tr></thead><tbody>{rows}</tbody></table></div>
<p><a href="{source}">Reported worldwide deliveries</a> cover all {maker} sites.
{airport} counts include repeat tests and departures that may later return.
We use complete months and require full leg coverage including 30 prior days for exits.
Dashes indicate missing support or an undefined correlation. Pearson r needs six
varying monthly pairs here. Revised history, seasonality and site mix limit interpretation.
This comparison cannot establish delivery accuracy or predictive value.</p></details>"""


def events(data, industrial, allowed, site):
    records = {}
    airport = assembly.AIRPORTS[site.icao]
    if not set(site.manufacturers).issubset(airport["lines"]):
        raise ValueError(f"{site.id}: manufacturer absent from airport registry")
    with (data / "downloads/events.csv").open(newline="") as stream:
        for row in csv.DictReader(stream):
            if row["event_type"] != "first_observation":
                continue
            types = assembly.programmes(airport, date.fromisoformat(row["date"]))
            maker, family = types.get(row["actype"], (None, None))
            if maker not in site.manufacturers:
                continue
            rules = siteconfig.manufacturer_rules(maker)
            if not any((row.get(field) or "").strip().upper().startswith(
                    tuple(rules.get(field + "_prefixes", ()))) for field in ("registration", "callsign")):
                continue
            key = f'first/{row["date"]}/{row["icao"]}'
            records[key] = dict(date=row["date"], icao=row["icao"], manufacturer=maker,
                                programme=family, registration=row["registration"],
                                kind="first_observation")
    for aircraft in industrial["aircraft"]:
        for leg in aircraft["events"]:
            if leg["origin"] == site.icao and leg["destination"] not in (None, "", site.icao):
                types = assembly.programmes(airport, date.fromisoformat(leg["date"]))
                maker, family = types.get(aircraft.get("actype"), (None, None))
                if maker not in site.manufacturers:
                    maker = family = None
                records["exit/" + leg["leg_id"]] = dict(date=leg["date"], icao=leg["icao"],
                    manufacturer=maker, programme=family, kind="candidate_exit")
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


def downloads(site, daily, industrial, result, profile):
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
    names = ["legs.parquet", "events.json", "event-diff.json"]
    save(api / "events.json", events(data, industrial, allowed, profile))
    previous = site.parents[2] / "data/manifests/public-events" / (profile.id + ".json")
    event_delta(api, previous, cutoff)
    if result:
        save(api / "backtest.json", result)
        names.append("backtest.json")
    hashes = {name: digest(api / name) for name in names}
    save(api / "latest.json", dict(schema_version=1, site=site.name, tier="public",
         **profile.metadata(),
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
    catalogue = []
    for path in sorted(root.glob("*/data/daily.json")):
        site = path.parent.parent
        profile = siteconfig.load_site(site.name)
        data = path.parent
        daily = load(path)
        if daily["meta"]["tier"] != root.name:
            raise ValueError("mixed editions")
        status = load(data / "coverage.json")["freshness"]
        pct = status["coverage_pct"]
        coverage = "unknown" if pct is None else f"{pct}%"
        observed = escape(status["last_observed"] or "unknown")
        makers = escape(", ".join(profile.manufacturers))
        label = (f'<strong>{escape(profile.short_name)} ({escape(profile.icao)})</strong>'
                 f' · {makers} · {escape(profile.status)} · Last observed {observed} UTC'
                 f' · Archive coverage {coverage} · Receiver gaps {escape(status["receiver_gap"])}')
        missing = status.get("missing_archive_days")
        if missing:
            label += f" · {len(missing)} unprocessed archive days"
        if root.name == "public":
            label += " · 7-day delay"
        summaries.append(f'<div><a href="{escape(site.name)}/">{label}</a></div>')
        industrial = load(data / "industrial.json")
        result = comparison(daily, industrial, profile)
        if root.name == "public":
            downloads(site, daily, industrial, result, profile)
            catalogue.append(dict(site=profile.id, **profile.metadata(),
                                  manifest=f"../../{profile.id}/api/v1/latest.json",
                                  sha256=digest(site / "api/v1/latest.json")))
            label += ' · <a href="api/v1/latest.json">API v1</a>'
        insert(site / "index.html", "<div>" + label + "</div>" + (render(result) if result else ""))
    if not summaries:
        raise ValueError("no published sites")
    if root.name == "public":
        directory = root / "api/v1"
        directory.mkdir(parents=True, exist_ok=True)
        save(directory / "latest.json", dict(schema_version=1, tier="public", sites=catalogue))
    # The landing page keeps its own hero and site sections; the data-coverage
    # aside is only inserted into each site's index page.


if __name__ == "__main__":
    build(Path(sys.argv[1]))
