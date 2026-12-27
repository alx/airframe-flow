"""Generate an air-gapped daily Radar input from the publisher's reference feeds."""

import json
import os
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import aircraft_probability as model
import siteconfig


def build(data, today):
    store = data / "assembly"
    report = json.loads((store / "probabilities.json").read_text())
    if report["run"] != str(today):
        raise ValueError("refresh aircraft_probability before exporting")
    aliases = {sid: siteconfig.load_site(sid).icao for sid in siteconfig.site_ids()}
    files = [
        data / "reference/phils/deliveries.json",
        *sorted((store / "labels").glob("*.json")),
    ]
    sources = [json.loads(p.read_text()) for p in files if p.exists()]
    sources = [d for d in sources if d["generated_at"][:10] <= str(today)]
    records = {}
    for doc, scored in zip(sources, report["reports"], strict=True):
        if (
            doc["generated_at"] != scored["data_vintage"]
            or doc.get("source") != scored["source"]
        ):
            raise ValueError("reference feed changed during export")
        end = date.fromisoformat(scored["through"])
        if end != min(
            today - timedelta(days=1), date.fromisoformat(doc["coverage"]["to"])
        ):
            raise ValueError("coverage mismatch")
        start = date.fromisoformat(doc["coverage"]["from"])
        events = defaultdict(dict)
        for key, label in (("first_flights", "first"), ("deliveries", "delivered")):
            for r in doc[key]:
                ident = model.identity(r, aliases)
                if ident and start <= date.fromisoformat(r["date"]) <= end:
                    e = events[ident]
                    if label not in e or r["date"] < e[label]:
                        e[label] = r["date"]
                        e[label + "_source"] = r.get("source_url") or doc.get("source")
        outstanding = {
            (r["airport"], r["maker"], r["programme"], r["msn"]): r
            for r in scored["aircraft"]
        }
        for ident, event in events.items():
            code, maker, family, msn = ident
            uid = "|".join((maker, family, msn))
            if event.get("first", "") > event.get("delivered", "9999"):
                continue
            row = dict(
                id=uid,
                airport=code,
                maker=maker,
                programme=family,
                msn=msn,
                through=str(end),
                vintage=doc["generated_at"],
                coverage_start=str(start),
                **event,
            )
            if ident in outstanding:
                r = outstanding[ident]
                row.update(hex=r["hex"], peers=r["peers"], hits=r["hits"])
            # One authoritative continuous feed per airframe. Never mix coverage windows.
            if uid in records and records[uid] != row:
                raise ValueError(f"resolve conflicting label sources for {uid}")
            records[uid] = row
    if not records:
        raise ValueError("no serial-numbered evidence")
    return dict(issued=str(today), aircraft=list(records.values()))


if __name__ == "__main__":
    dest = Path(sys.argv[1]).resolve()
    if siteconfig.ROOT.resolve() in dest.parents:
        raise ValueError("use a private directory outside the publisher checkout")
    os.umask(0o077)
    payload = build(siteconfig.ROOT / "data", datetime.now(timezone.utc).date())
    tmp = dest.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload))
    tmp.replace(dest)
