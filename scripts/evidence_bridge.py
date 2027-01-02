"""Optional customer-side evidence sync, webhook outbox and private decision API."""
import argparse
from datetime import datetime, timezone
import hmac
import json
import os
import sqlite3
from urllib.request import build_opener, HTTPRedirectHandler, Request
from wsgiref.simple_server import make_server

FEED = 'https://airframe-flow.com/evidence/index.json'


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def connect(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS reports (
          id TEXT, revision INTEGER, snapshot TEXT, sent_at TEXT,
          PRIMARY KEY(id,revision));
        CREATE TABLE IF NOT EXISTS decisions (
          decision TEXT, owner TEXT, decided_at TEXT, id TEXT, revision INTEGER,
          PRIMARY KEY(decision,id,revision));
        CREATE TABLE IF NOT EXISTS reviews (
          decision TEXT, id TEXT, revision INTEGER, received_at TEXT, reviewed_at TEXT,
          outcome TEXT, PRIMARY KEY(decision,id,revision));
    """)
    return db


def ingest(db, feed):
    if feed['schema'] != 1 or not feed['versions']:
        raise ValueError('Unsupported or empty archive')
    with db:
        initial = not db.execute('SELECT 1 FROM reports LIMIT 1').fetchone()
        for row in feed['versions']:
            key = row['id'], row['revision']
            snapshot = json.dumps(row, sort_keys=True)
            existing = db.execute('SELECT snapshot FROM reports WHERE id=? AND revision=?', key).fetchone()
            if existing:
                if existing[0] != snapshot:
                    raise ValueError('Changed historical version')
                continue
            if key[1] > 1 and not db.execute('SELECT 1 FROM reports WHERE id=? AND revision=?',
                                              (key[0], key[1]-1)).fetchone():
                raise ValueError('Missing prior version')
            db.execute('INSERT INTO reports VALUES (?,?,?,?)',
                       (*key, snapshot, 'baseline' if initial or key[1] == 1 else None))


def now():
    return datetime.now(timezone.utc).isoformat()


def sync(db):
    opener = build_opener(NoRedirect)
    with opener.open(FEED, timeout=30) as response:
        ingest(db, json.load(response))
    url = os.getenv('EVIDENCE_WEBHOOK')
    if not url:
        return
    if not url.startswith('https://'):
        raise ValueError('HTTPS webhook required')
    secret = token('EVIDENCE_WEBHOOK_KEY')
    for row in db.execute('SELECT * FROM reports WHERE sent_at IS NULL ORDER BY id,revision').fetchall():
        body = row['snapshot'].encode()
        req = Request(url, data=body, headers={
            'Content-Type': 'application/json',
            'Idempotency-Key': f"{row['id']}-v{row['revision']}",
            'X-Evidence-Signature': hmac.digest(secret, body, 'sha256').hex()})
        with opener.open(req, timeout=15) as result:
            if not 200 <= result.status < 300:
                raise ValueError('Webhook not accepted')
        with db:
            db.execute('UPDATE reports SET sent_at=? WHERE id=? AND revision=?',
                       (now(), row['id'], row['revision']))


def record(db, route, data):
    key = data['id'], data['revision']
    if not db.execute('SELECT 1 FROM reports WHERE id=? AND revision=?', key).fetchone():
        raise ValueError('Unknown version')
    if route == '/impact':
        rows = db.execute("""SELECT d.*, r.received_at,r.reviewed_at,r.outcome FROM decisions d
            LEFT JOIN reviews r ON d.decision=r.decision AND d.id=r.id AND r.revision=?
            WHERE d.id=? AND d.revision<?""", (key[1], *key)).fetchall()
        return {'impact': 'review required' if any(not r['reviewed_at'] for r in rows)
                else 'reviewed' if rows else 'unknown', 'dependencies': [dict(r) for r in rows]}
    decision = data['decision']
    if not decision:
        raise ValueError('Decision ID required')
    with db:
        if route == '/link':
            if not data['owner'] or datetime.fromisoformat(data['decided_at']).tzinfo is None:
                raise ValueError('Owner and dated decision required')
            db.execute('INSERT INTO decisions VALUES (?,?,?,?,?)',
                       (decision, data['owner'], data['decided_at'], *key))
        elif route in ('/receipt', '/review'):
            args = decision, *key
            if not db.execute('SELECT 1 FROM decisions WHERE decision=? AND id=? AND revision<?', args).fetchone():
                raise ValueError('No earlier dependency')
            if route == '/receipt':
                db.execute('INSERT OR IGNORE INTO reviews VALUES (?,?,?,?,NULL,NULL)', (*args, now()))
            elif not data['outcome'] or not db.execute("""UPDATE reviews SET reviewed_at=?,outcome=?
                    WHERE decision=? AND id=? AND revision=? AND reviewed_at IS NULL""",
                    (now(), data['outcome'], *args)).rowcount:
                raise ValueError('Review requires an open receipt')
        else:
            raise ValueError('Unknown route')
    return {'ok': True}


def token(name):
    value = os.environ[name].encode()
    if len(value) < 32:
        raise ValueError('Use a random secret of at least 32 bytes')
    return value


def application(db, secret):
    def api(env, start):
        status, response = '401 Unauthorized', {'error': 'Unauthorized'}
        if hmac.compare_digest(env.get('HTTP_AUTHORIZATION', '').encode(), b'Bearer ' + secret):
            try:
                length = int(env.get('CONTENT_LENGTH') or 0)
                if env['REQUEST_METHOD'] != 'POST' or not 0 < length <= 16384:
                    raise ValueError('Invalid request')
                response = record(db, env['PATH_INFO'], json.loads(env['wsgi.input'].read(length)))
                status = '200 OK'
            except (KeyError, ValueError, TypeError, sqlite3.Error, OverflowError):
                status, response = '400 Bad Request', {'error': 'Invalid request or transition'}
        start(status, [('Content-Type', 'application/json'), ('Cache-Control', 'no-store')])
        return [json.dumps(response).encode()]
    return api


if __name__ == '__main__':
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['sync', 'serve'])
    parser.add_argument('database')
    args = parser.parse_args()
    connection = connect(args.database)
    if args.command == 'sync':
        sync(connection)
    else:
        with make_server('127.0.0.1', 8765, application(connection, token('EVIDENCE_TOKEN'))) as server:
            server.serve_forever()
