"""Single-node store. Keep state outside web roots and publisher releases."""

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone


def today():
    return datetime.now(timezone.utc).date()


@contextmanager
def connect():
    db = sqlite3.connect(os.environ["RADAR_DB"], timeout=10)
    db.row_factory = sqlite3.Row
    try:
        with db:
            yield db
    finally:
        db.close()


def init():
    with connect() as db:
        db.executescript("""
        pragma journal_mode=WAL;
        create table if not exists snapshots(day text primary key, body text not null);
        create trigger if not exists no_edits before update on snapshots begin select raise(abort,'frozen'); end;
        create trigger if not exists no_removal before delete on snapshots begin select raise(abort,'frozen'); end;
        """)
