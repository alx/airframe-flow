"""Append the first accepted issue of the UTC day to a private, local archive."""
import json
import os
import sys
from pathlib import Path

from .engine import freeze, latest
from .store import connect, init, today


def record(source):
    root = Path(__file__).resolve().parents[1]
    if root in Path(os.environ["RADAR_DB"]).resolve().parents:
        raise ValueError("use a private database outside the publisher checkout")
    init()
    with connect() as db:
        db.execute("begin immediate")
        current = latest(db)
        if current.get("issued") != str(today()):
            current = freeze(db, json.loads(source.read_text()), today())
        rows = current["aircraft"].values()
        print(current["issued"], len(rows), "aircraft",
              sum("30" in r["probabilities"] for r in rows), "supported at 30 days")


if __name__ == "__main__":
    os.umask(0o077)
    record(Path(sys.argv[1]))
