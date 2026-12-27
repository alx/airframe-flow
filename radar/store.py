"""Single-node store. Keep state outside web roots and publisher releases."""

import json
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
        create table if not exists users(email text primary key,customer text unique,plan integer default 0,
            expiry integer default 0, token text unique, book text default '{}',topics text default '[]');
        create table if not exists challenges(email text primary key, digest text, until integer, tries integer);
        create table if not exists sessions(digest text primary key,email text,until integer);
        create table if not exists limits(bucket text primary key,n integer,until integer);
        create table if not exists notifications(day text,email text,topic text,channel text,sent integer default 0,
             primary key(day,email,topic,channel));
        create table if not exists consent(email text,at integer,topics text);
        """)


def level(user, now):
    return user["plan"] if user and user["expiry"] > now else 0


def visible_book(user, tier):
    book = json.loads(user["book"])
    if tier < 3:
        return {key: dict(v, capital=0, rent=0) for key, v in book.items()}
    return book
