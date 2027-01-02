# Airframe Flow evidence

Use [the archive](https://airframe-flow.com/evidence/) to search Airbus reports
by MSN, registration or evidence ID. Set a UTC time to see the last version
recorded at or before that moment. Copy the version URL into a decision record.
For example, the first-flight record for F-WWYZ is
[AF-D2705E5D43B3C44C v1](https://airframe-flow.com/evidence/AF-D2705E5D43B3C44C/v1/).
Append record.json or record.pdf to that URL to download the snapshot.
Removing v1/ gives the changing history page.

The [machine feed](https://airframe-flow.com/evidence/index.json) contains
schema 1 and versions ordered by ID and revision. Store the pair (id, revision)
and detected_at alongside the decision. For an as-of query select the highest
revision whose detected_at is at or before the timestamp for each ID, then
filter on MSN. Selecting by MSN first can resurrect a corrected assignment.

The event date describes a reported first flight or delivery. Detection is
the UTC build timestamp from the first saved edition containing that value.
It cannot establish source availability, exact website publication time,
recipient knowledge, or legal handover. Coverage begins at the saved baseline.
The 13085/2136 correction predates the ledger. It is not a two-version example.

Anchors follow the existing alert rules. A first flight uses site, date and
test registration. Delivery uses Airbus MSN. Changing the anchor can create a
different ID. Conflicting or missing inputs leave the last record available
and mark its history inactive. A source URL alone does not trigger a revision.
A source article can differ from a reviewed value. Source documents are not
archived. The archive covers reviewed Airbus reports, excluding ADS-B samples,
registry imports and model estimates.

## Publication and recovery

The serialized Pages workflow reads the previous live newsletter.json before
publishing. revision_state.known and revision_state.archive carry the current
and earlier snapshots independently of the 90-day email queue. Preserve these
fields across upgrades and restore from a saved edition before any rollback.
A tier change requires a separate archive review to prevent disclosure across
tiers. This is a versioned static archive with no independent immutable storage.
Keep downloaded JSON for audit retention. PDF appearance may change across
renderer upgrades.

## Optional private integration

Run the standard-library Python 3.12 adapter on the customer's machine.
Keep the SQLite file outside any public directory. Start with a fresh path.

    python scripts/evidence_bridge.py sync ~/evidence.sqlite
    export EVIDENCE_TOKEN="$(python -c 'import secrets; print(secrets.token_hex(32))')"
    python scripts/evidence_bridge.py serve ~/evidence.sqlite

Schedule sync separately after each publication or hourly. The initial sync
seeds history silently. Later syncs enqueue revisions above v1. New initial
versions, including late arrivals, are available in the feed. Set
EVIDENCE_WEBHOOK to a trusted HTTPS receiver and EVIDENCE_WEBHOOK_KEY to a
separate random secret of at least 32 bytes to forward queued revisions.
Without a receiver, the queue remains local. Verify X-Evidence-Signature as
the hex HMAC-SHA256 of the raw JSON body. Deduplicate by Idempotency-Key
(ID-vN). Each sync retries unaccepted deliveries. Only public versions leave
the machine. HTTP acceptance is a transport result.

The single-tenant reference API binds to 127.0.0.1:8765. Keep it local.
Send JSON POST requests with Authorization Bearer followed by EVIDENCE_TOKEN.
All requests take id and integer revision. For example, POST /link with

    {"id":"AF-D2705E5D43B3C44C","revision":1,"decision":"D-17","decided_at":"2027-01-03T08:30:00Z","owner":"fleet-review"}

For a later version, POST /impact with its id and revision. This returns
explicit dependencies on earlier versions and their review status. Unlinked
impact stays unknown. POST /receipt with the new id, revision and decision,
then POST /review with those fields plus outcome after reassessment. Timestamps
are recorded separately. Customers determine what action to take. The API
does not infer decisions from email clicks or dashboard views.
