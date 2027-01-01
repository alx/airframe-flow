# MSN refill on the publisher

Run in the existing Airframe Flow checkout containing the completed fleet data.
Wait for the fleet loop to exit and inspect data/assembly/sync.json for outstanding
dates. The loop releases its lock between dates. A free lock alone is insufficient.
Avoid overlap with daily_update.sh. Use the existing Python 3.11+ virtualenv
with Polars and PyYAML. No ADS-B download, Rust parsing, checkout cleanup,
flight file rewrite, site build or deployment is part of this command.

```bash
make msn-preview
make msn-refill
make msn-verify
```

Preview downloads and caches metadata and reports the result without installing
a database. Refill reuses today's cache, builds and checks a temporary SQLite
file and atomically replaces data/assembly/msn/current.sqlite. Verify expects
MSN_VERIFIED and checks the database against data/assembly/msn/report.json.
If the fleet lock is busy, the Python CLI exits 3. Make returns its own error
status. Wait for the concurrent job to finish before retrying.

Read the before and after counts as distinct manufacturer/MSN keys with manual
and Phil's evidence alone versus the same observations with registry evidence.
The added and removed counts compare these sets within this run. Inspect removals
and conflicts. Per-site counts cover industrial observations, including unresolved
ones. Airframes can have multiple sources. Report missing airports and sources,
and do not treat a zero-row site as complete coverage.

## Evidence and repeat runs

- The site daily directories and data/assembly/<ICAO>/daily follow config/assembly.json.
  Legacy partitions are filtered in memory. Only the configured Hugo sites
  receive public pages. The local database includes other enabled assembly fields.
- FAA ACFTREF and MASTER come from https://registry.faa.gov/database/ReleasableAircraft.zip.
  Valid and manufacturer dealer registrations require a certificate issue date,
  an exact address and a unique matching registration. The observation must fall
  between certificate issue and snapshot date inclusive. Knowledge begins at
  the snapshot. Projected JSONL caches retain no owner names or addresses.
  To replay an older ZIP use the actual snapshot date, for example
  `.venv/bin/python3 scripts/processing/msn_refill.py --faa /path/FAA.zip --as-of 2026-10-01 --apply`.
- OpenSky's aircraft metadata updates are on hold
  (https://opensky-network.org/data/aircraft). The optional August 2025
  snapshot produces private review candidates only. Supply a local CSV with
  --opensky if download fails. Its contents cannot overwrite a dated identity.
  See Schäfer et al., Bringing Up OpenSky, IPSN 2014.
- The existing data/reference/phils/deliveries.json feed and curated identity
  windows remain active. Refresh stale Phil's data with the existing reference
  extractor before the run. Fleet reports are independent of observed aliases.
- For authorized ATDB, AirplaneDB or other provider exports, map data to
  UTF-8 CSVs under data/assembly/msn/imports/ with this exact header.

```csv
manufacturer,msn,icao24,registration,valid_from,valid_to,known_on,source
```

Use YYYY-MM-DD dates, a six-character hex address and a public source label
or URL. Only use evidence cleared for publication. These files are consumed
on every run. No vendor accounts, credentials or automated scraping are used.

To replay only local files, run
`.venv/bin/python3 scripts/processing/msn_refill.py --apply`.
Use the following read-only queries on current.sqlite.

```sql
SELECT * FROM alias_changes ORDER BY day DESC LIMIT 20;
SELECT * FROM delivery_reports ORDER BY day DESC LIMIT 20;
SELECT * FROM conflicts LIMIT 20;
SELECT * FROM review LIMIT 20;
SELECT site, count(*) FROM unresolved GROUP BY site;
```

A registration change is a lead. It does not establish a delivery. The
delivery_reports table records separately sourced fleet reports. The evidence
table carries the effective dates, known-on date, source and confidence for
additional accepted input records. Each snapshot digest is in sources.

Installing current.sqlite opts the existing daily publisher into automatic
refresh before tier rendering. A failed refresh logs a warning and leaves the
previous database available. Both tiers recheck the evidence against their own
observations and knowledge cutoff. A new FAA snapshot can take the public
delay window to appear. Review candidates, raw imports and the SQLite store
stay outside dist. To disable, move the msn directory aside between builds.
