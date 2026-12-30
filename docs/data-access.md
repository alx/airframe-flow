# Using Airframe Flow data

## Can my team combine observations with our own data?

Internal analysis within one organisation generally falls outside ODbL
share-alike (§4.5c). A private risk model can use observations without
automatically opening the model or the internal database. Keep independent
tables and provenance separate. A collection of independent databases can
retain separate licences. Combining substantial records into a new enriched
database can instead create a Derivative Database.

Before sending results to clients, affiliates or partners, check the boundary.

- A chart or written analysis can be a Produced Work. Give prominent source
  and licence notice with the output. The chart can carry its own terms.
- Public use of a Derivative Database, including through a Produced Work
  made from it, can trigger share-alike and a machine-readable offer to
  recipients. Provide the derivative or all qualifying changes and
  reconstruction instructions, free online. A later public ZIP may differ
  from the edition recipients need.
- A subscriber may redistribute covered data, including promptly, subject to
  the licence. Keep notices, attribution and licence links. Do not impose
  downstream restrictions on covered copies. Check separate permissions
  for third-party figures, commentary and other material in a package.

Suggested notice for observations
> Contains information from the [adsb.lol historical archive](https://www.adsb.lol/docs/open-data/historical)
> via Airframe Flow, available under [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/).

Read [§§4.2–4.7](https://opendatacommons.org/licenses/odbl/1-0/) and
[licence details](../LICENSE-DATA.md). Ask counsel about substantial extracts,
external model outputs, joins and hosted access before distribution.
This guide is general information.

## Why pay?

The [pilot](weekly-archives.md) targets earlier access and weekly comparisons.
A copied file captures one vintage. Recurring value comes from tracking revisions,
maintaining schema compatibility and retaining history across backfills.
Agree watchlist coverage, incident response, uptime targets and vintage retention
in writing before relying on them. No SLA is advertised here.

## Read the delayed feed

After the first delayed build, start with `/api/v1/latest.json`. Resolve each
manifest relative to the catalogue URL and verify its sha256. Each
`/<site>/api/v1/latest.json` identifies the airport ICAO, monitored manufacturers,
programmes and status. Published and backfill sites can both have downloads.
Treat backfill counts as provisional. Require schema_version 1 and tier public.
Resolve sha256 keys beside latest.json, verify each digest and retry the
manifest on mismatch. Cache previous verified files to detect revisions.
Additive fields may appear in v1. Breaking changes require a new version.
The existing manifest.json covers daily partitions and the additional files.
Its revision identifies the upstream industrial snapshot. Compare file hashes
for downstream changes. The legacy full build does not publish these new feeds.

- **legs.parquet** combines the site's published movement history in UTC day
  order. Use the [sample schema](samples/legs.csv). Fields are strings except
  nullable Unix seconds (float64). Preserve ICAO leading zeros. Identity can
  change. Deduplicate across sites with care. Summary-only days cannot recover
  discarded movements. Use coverage.json beside the Parquet for reconstruction
  capability and the daily map for simplified geometry.
- **events.json** uses first observation date and aircraft address for entries,
  and departure leg ID for candidate exits at the selected airport. First
  observations require an eligible local type on that date and a matching test
  registration or callsign prefix. They describe the first sighting in this
  archive. A later test callsign does not turn an earlier observation into an
  event. Exit manufacturer and programme can be null when unresolved. An exit
  remains an event after a return. Poll event-diff.json for changes since
  the publisher's previous native upload. Apply only if base_sha256 matches
  your cached events.json. On first run, publisher reset, rollback or missed
  update, refresh the snapshot. Compare any two verified vintages with
  `python scripts/event_diff.py previous.json events.json` for JSON Lines
  additions, revisions and removals. A corrected ID produces removal and addition.
- **Site data/quality.json and data/coverage.json** share freshness. The latest
  positive aircraft count can predate processing. Coverage divides processed
  production archive days by available production days within the edition.
  A missing January release can leave this at 100%. Monitor last_available,
  last_processed and last_observed separately against UTC and the tier cutoff.
  Receiver gaps remain unknown without independent station telemetry.

## Historical comparison

A published site with a single monitored manufacturer and a matching monthly
reference gets a comparison on its landing page and in delayed backtest.json.
The initial comparisons for Toulouse, Mirabel and Mobile compare local series
with [Airbus worldwide monthly totals reported by AeroTime](https://www.aerotime.aero/articles/airbus-aircraft-deliveries-orders-october-2026).
January–October 2026 totals sum to 621, including 547 through September,
consistent with [Airbus's nine-month report](https://mediaassets.airbus.com/pm_38_946_946371-m2y4s6v7cr.pdf).
These third-party reference figures are separate from the ODbL observations.

Sum daily test candidate aircraft counts over complete UTC months. Count
cohort departure events separately with full routing capability throughout
the month and a 30-day lead-in. Each series has its own eligible months.
Missing days exclude a month. Report same-month Pearson r only for six or
more pairs with variation in both series. This descriptive threshold gives
no significance guarantee. Repeated tests, returns, historical revisions,
seasonality and other assembly lines can drive the result. A prospective
test would freeze vintages before the delivery announcement and compare
forecast errors against a seasonal baseline.

## Adding an assembly line

1. Register the airport, lines, type codes and any effective dates in
   [assembly.json](../config/assembly.json). A research line can share a runway
   with a monitored programme. Toulouse, for example, has an ATR research line.
2. In [sites.yaml](../config/sites.yaml), select the monitored manufacturers,
   programmes, airport, logistics capability and status. Use `backfill` during
   ingestion. Each manufacturer profile names the classifier's test identity
   and first-observation prefixes. A new constructor also needs verified
   classification rules, source evidence and tests that exclude normal traffic.
3. Build both tiers and inspect coverage, candidate events and historical legs.
   Event baselines under `data/manifests/public-events/<site>.json` are independent.
   Keep the site ID stable across releases. Each new site starts without a baseline.
4. Promote to `published` after reviewing reception and identity quality.
   The delivery outlook filters by published site and maker. Add independently
   sourced monthly totals in [delivery-benchmarks.json](../config/delivery-benchmarks.json)
   to enable comparison. A missing reference or mixed manufacturer count
   suppresses the comparison without suppressing the event feed.

The historical `airbus_candidates` daily field remains Airbus-specific.
Use `test_flight_candidates` for the monitored manufacturers at a site.

## Release cutover

After review, update the publisher checkout and rehearse with
`WEEKLY_ARCHIVES=1 PUBLISH_RELEASE=0 ./scripts/daily_update.sh`.
Inspect both tiers and use the [rollout checklist](weekly-archives.md).
Keep WEEKLY_ARCHIVES=1 on the production publisher. With release publishing
enabled it validates the delayed tar, then creates or refreshes the rolling
data-v1 tag in alx/airframe-flow and updates the legacy mirror. The publisher
needs release write access to both repositories. Verify SHA256SUMS and the
bundle before setting Actions variable AIRFRAME_NATIVE_RELEASE=1 and running
Pages. A failed native download stops deployment. Never restore a full bundle
to recover from a delayed release failure. The rolling tag is mutable.
Retain verified copies for historical replay.
