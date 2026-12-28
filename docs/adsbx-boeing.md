# Boeing coverage evaluation

Use the [ADS-B Exchange evaluation samples](https://www.adsbexchange.com/data-products/sample-data/)
to check whether the existing rules recognize takeoffs at Renton, Everett
and Charleston. Keep this data private. A commercial feed and publication
rights require separate review. The adapter runs independently of the
publisher and writes only under the ignored data/assembly/adsbx directory.

From the publisher checkout with curl, the project virtual environment
and the fleet Rust toolchain installed, run the following in Bash.

```bash
.venv/bin/python3 scripts/processing/adsbx_boeing.py --date 2026-{01..12}-01
```

This downloads the operations index for each first of the month, then fetches
one trace per unique address and day with a BOE-prefixed takeoff at a target
airport. The 12 dates used about 220 MiB of compressed indexes. Use --offline
to replay cached samples. Use --parser PATH to supply a built fleet binary.
The cache validates UTC date and ICAO address before accepting a trace.
An unavailable required download fails the run. The same-day files already
validated are reusable.

To compare a single day with an existing extracted adsb.lol archive, run

```bash
.venv/bin/python3 scripts/processing/adsbx_boeing.py --date 2026-12-01 \
  --lol-raw data/raw/adsblol/2026/2026-12-01/extracted
```

Results are saved under the date in report.json or comparison.json. The latter
lists missing adsb.lol trace files. Verify archive completeness independently.
The comparison is conditional on Exchange reporting a BOE takeoff. It cannot
estimate total coverage or find departures unique to adsb.lol.

## Reading the results

The takeoffs field counts all indexed takeoffs. Each event checks one address
in a 30 km circle within five minutes either side of the indexed time.
The fleet audit applies its usual source, freshness, ground and climb rules.
A programme match also requires a configured type for that site and date.
Retention is assessed over the entire aircraft-day. Repeated takeoffs count
separately and nearby windows may overlap. The nested diagnostic instead
counts distinct addresses across the day for the selected cohort only.
A zero-candidate day has no traces to audit.

BOE callsigns can include support aircraft. Missing type metadata, visiting
aircraft and local operations all complicate attribution. Never equate these
counts with production, first flights or deliveries. Check independent serial
number and registration evidence before promoting any event.

## Airborne departure inference (2026-12-28)

Charleston (KCHS) has no usable ground coverage in adsb.lol, so the strict
ground-to-climb rule finds no departures there. `assembly.audit` now reports a
second, weaker evidence level separately:

* `departures` / `type_matches` - ground-confirmed (confidence `ground_confirmed`).
* `airborne_departures` / `airborne_type_matches` - a climbing low fix
  (ground speed >= 70 kt, vertical rate >= 300 fpm, height -300..1500 ft)
  followed by a fix above the low band within 10 minutes, with no ground fix
  (confidence `airborne_inferred`).

First-of-month ADS-B Exchange samples, 12 dates in 2026, BOE takeoffs:

| airport | BOE takeoffs | strict | airborne-only | either | programme match | retained |
|---|---|---|---|---|---|---|
| KRNT | 16 | 15 | 0 | 15 | 3 | 16 |
| KPAE | 14 | 10 | 3 | 13 | 5 | 14 |
| KCHS | 7 | 0 | 7 | 7 | 1 | 7 |

The airborne rule recovers all seven Charleston takeoffs that the strict rule
misses; at Everett it adds three. This is a selected sample of BOE takeoffs, not
a fleet-wide recall measure. Evaluation data stays under the ignored
`data/assembly/adsbx` directory and is never published.
