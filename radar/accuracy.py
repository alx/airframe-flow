"""Audit frozen Radar issues against private, independently reviewed observations."""

import argparse
import json
import re
import sqlite3
from collections import Counter
from datetime import timedelta
from pathlib import Path
from statistics import mean

from .engine import DAY, HORIZONS
from .store import today


def reviews(rows, as_of):
    result = {}
    for row in rows:
        uid = row["id"]
        if uid in result or len(uid.split("|")) != 3 or not all(uid.split("|")):
            raise ValueError(f"duplicate or invalid identity: {uid}")
        if not row["source"].strip() or not row["airport"].strip():
            raise ValueError(f"missing review evidence: {uid}")
        first = DAY(row["first"])
        known = DAY(row["known_on"])
        if first > known or known > as_of:
            raise ValueError(f"invalid review date: {uid}")
        if not re.fullmatch("[0-9a-fA-F]{6}", row["hex"]):
            raise ValueError(f"invalid reviewed address: {uid}")
        if "through" in row:
            end = DAY(row["through"])
            if not first <= end <= known:
                raise ValueError(f"invalid follow-up: {uid}")
        if "delivered" in row and (
            "through" not in row
            or not first <= DAY(row["delivered"]) <= DAY(row["through"])
        ):
            raise ValueError(f"delivery outside follow-up: {uid}")
        result[uid] = row
    return result


def matches(row, truth):
    return (
        row["airport"] == truth["airport"]
        and DAY(row["first"]) == DAY(truth["first"])
        and row["hex"].lower() == truth["hex"].lower()
    )


def ratio(a, b):
    return round(a / b, 4) if b else None


def metrics(pairs):
    return dict(
        n=len(pairs),
        mean_prediction=round(mean(p for p, y in pairs), 4) if pairs else None,
        delivered_rate=round(mean(y for p, y in pairs), 4) if pairs else None,
        brier=round(mean((p - y) ** 2 for p, y in pairs), 4) if pairs else None,
    )


def settle(issues, labels, days, as_of):
    pairs = []
    skipped = Counter()
    for uid, (issued, row) in issues.items():
        end = issued + timedelta(days=days)
        truth = labels.get(uid)
        if end >= as_of:
            skipped["pending"] += 1
        elif not truth:
            skipped["unreviewed"] += 1
        elif not matches(row, truth):
            skipped["identity_conflict"] += 1
        elif "through" not in truth or DAY(truth["through"]) < end:
            skipped["incomplete"] += 1
        elif truth.get("delivered") and DAY(truth["delivered"]) <= DAY(row["through"]):
            skipped["already_delivered"] += 1
        else:
            delivered = truth.get("delivered")
            pairs.append(
                (
                    row["probabilities"][str(days)],
                    int(bool(delivered) and DAY(delivered) <= end),
                )
            )
    return dict(
        days=days, supported=len(issues), excluded=dict(skipped), **metrics(pairs)
    )


def audit(db, rows, as_of):
    labels = reviews(rows, as_of)
    candidates = set()
    identified = {}
    issues = {h: {} for h in HORIZONS}
    model = None
    snapshots = 0
    for (body,) in db.execute(
        "select body from snapshots where day <= ? order by day", (str(as_of),)
    ):
        doc = json.loads(body)
        snapshots += 1
        if model is not None and doc["model"] != model:
            raise ValueError("separate archives by model version")
        model = doc["model"]
        for uid, row in doc["aircraft"].items():
            if not row.get("first") or row.get("delivered"):
                continue
            if uid != "|".join((row["maker"], row["programme"], str(row["msn"]))):
                raise ValueError(f"inconsistent aircraft key: {uid}")
            candidates.add(uid)
            if not row.get("hex"):
                continue
            if uid in labels and labels[uid]["source"].strip() == row.get(
                "first_source"
            ):
                raise ValueError(f"review reuses first-flight source: {uid}")
            identified.setdefault(uid, row)
            for h in HORIZONS:
                if str(h) in row["probabilities"]:
                    issues[h].setdefault(uid, (DAY(doc["issued"]), row))

    reviewed = identified.keys() & labels.keys()
    correct = sum(matches(identified[u], labels[u]) for u in reviewed)
    return dict(
        as_of=str(as_of),
        model=model,
        snapshots=snapshots,
        identity=dict(
            candidates=len(candidates),
            identified=len(identified),
            unmatched=len(candidates) - len(identified),
            reviewed=len(reviewed),
            correct=correct,
            conflicts=len(reviewed) - correct,
            reviewed_unmatched=len((candidates & labels.keys()) - identified.keys()),
            outside_archive=len(labels.keys() - candidates),
            match_rate=ratio(len(identified), len(candidates)),
            review_coverage=ratio(len(reviewed), len(identified)),
            precision=ratio(correct, len(reviewed)),
        ),
        delivery=[settle(issues[h], labels, h, as_of) for h in HORIZONS],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("reviews", type=Path)
    args = parser.parse_args()
    db = sqlite3.connect(args.archive.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        result = audit(db, json.loads(args.reviews.read_text()), today())
        print(json.dumps(result, indent=2))
    finally:
        db.close()


if __name__ == "__main__":
    main()
