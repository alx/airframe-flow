"""Version reviewed public reports at publication time, independently of event time."""
from collections import defaultdict
from datetime import date, timedelta
from hashlib import sha256
import json
import re

if __package__:
    from . import evidence
    from .processing.airframes import reviewed_feed
else:
    import evidence
    from processing.airframes import reviewed_feed

TITLES = {"risk": "Delivery report revisions", "anomaly": "First-flight identity revisions"}
SOURCE = "toulouse/data/reference/phils/deliveries.json"


def records(root, through, sources=None):
    doc = json.loads((root / SOURCE).read_text())
    cutoff = min(str(date.fromisoformat(through) + timedelta(days=1)),
                 str(date.fromisoformat(doc["coverage"]["to"]) + timedelta(days=1)))
    reviewed = reviewed_feed(doc, min(cutoff, doc.get("cutoff") or cutoff))
    grouped = defaultdict(set)
    for topic, group in (("risk", "deliveries"), ("anomaly", "first_flights")):
        for row in reviewed[group]:
            msn = str(row.get("msn") or "").lstrip("0")
            site, day = row.get("site"), row["date"]
            reg = row.get("registration")
            if (not re.fullmatch("[0-9]+", msn) or not reg or not site
                    or (row.get("manufacturer") or "Airbus").lower() != "airbus"):
                continue
            anchor = msn
            if topic == "anomaly":
                if not row.get("test_registration"):
                    continue
                anchor = f"{site}/{day}/{row['test_registration']}"
            if sources is not None and row.get("source_url"):
                sources[topic + "/" + anchor] = row["source_url"]
            grouped[topic + "/" + anchor].add((day, msn, site, reg, row.get("to") or ""))
    # Conflicting reports and disappearances cannot establish a correction.
    return {key: list(next(iter(values))) for key, values in grouped.items() if len(values) == 1}


def update(root, data, previous, now):
    stamp = now.isoformat(timespec="seconds")
    sources = {}
    current = records(root, data["date"], sources)
    if not current:
        raise ValueError("No reviewed reports for revision baseline")
    prior = previous.get("revision_state")
    if previous["delayed"] != data["delayed"]:
        prior = None
    if prior and previous["date"] > data["date"]:
        raise ValueError("Refusing to rewind revision history")
    known = prior["known"].copy() if prior else {}
    batches = [b for b in previous.get("revisions", []) if prior and
               date.fromisoformat(b["at"][:10]) >= now.date() - timedelta(days=90)]
    changes = defaultdict(list)
    for key, value in sorted(current.items()):
        old = known.get(key)
        if old and old["value"] == value:
            continue
        known[key] = {"value": value, "seen": stamp, "source_url": sources.get(key)}
        topic = key.split("/")[0]
        # Only backdated delivery evidence for a previously seen airframe
        # qualifies as late. New coverage must not trigger fleet-wide mail.
        late = (prior and topic == "risk" and value[0] <= previous["date"]
                and value[1] in prior["first_msns"])
        if old or late:
            changes[topic].append({"key": key, "before": old, "after": value})
    data["revision_state"] = {"known": known, "first_msns": sorted({
        v[1] for k, v in current.items() if k.startswith("anomaly/")})}
    data["revisions"] = batches
    evidence.preserve(previous, data)
    state = data["revision_state"]
    if prior and "archive" not in prior:
        for key in current:
            if key in sources and "source_url" not in known[key]:
                known[key] = dict(known[key], source_url=sources[key])
    state["inactive"] = sorted(evidence.identifier(k) for k in known.keys() - current.keys())
    for rows in changes.values():
        for row in rows:
            key = row["key"]
            row["link"] = evidence.path(key, 1 + len(state["archive"].get(key, [])))
    for topic, rows in changes.items():
        batch = {"topic": topic, "at": stamp, "rows": rows}
        batch["id"] = sha256(json.dumps(batch, sort_keys=True).encode()).hexdigest()[:20]
        batches.append(batch)
    print(f"Tracking {len(current)} reports, {sum(map(len, changes.values()))} revisions")
