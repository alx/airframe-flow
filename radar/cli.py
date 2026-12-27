"""Run from a private scheduled job. Never expose an HTTP ingestion endpoint."""

import argparse
import json
from datetime import timedelta
from pathlib import Path

from .engine import freeze, latest
from .providers import dispatch, reconcile_customer
from .store import connect, init, today


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["freeze", "dispatch", "sync", "refresh"])
    parser.add_argument("input", type=Path, nargs="?")
    args = parser.parse_args()
    init()
    if args.command == "refresh":
        with connect() as db:
            db.execute("begin immediate")
            if latest(db).get("issued") != str(today()):
                doc = json.loads(args.input.read_text())
                if doc["issued"] == str(today() - timedelta(days=1)):
                    return
                freeze(db, doc, today())
        dispatch()
    elif args.command == "freeze":
        with connect() as db:
            db.execute("begin immediate")
            result = freeze(db, json.loads(args.input.read_text()), today())
            print(
                result["issued"],
                len(result["aircraft"]),
                "records",
                sum(bool(r["probabilities"]) for r in result["aircraft"].values()),
                "with predictions",
            )
    elif args.command == "dispatch":
        dispatch()
    else:
        with connect() as db:
            customers = db.execute(
                "select customer from users where customer is not null"
            ).fetchall()
        for (customer,) in customers:
            reconcile_customer(customer)


if __name__ == "__main__":
    main()
