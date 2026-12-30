# Airframe Flow

[Airframe Flow](https://airframe-flow.com/) tracks activity around aircraft final
assembly lines (FALs). Follow test flying, cohort exits and inventory ageing by
manufacturer, airport and programme. An ADS-B observation alone cannot confirm
a first flight, production count or delivery.

| Manufacturer | Assembly airport | Programmes | Coverage |
|---|---|---|---|
| Airbus | [Toulouse](https://airframe-flow.com/toulouse/) · LFBO | A320 family, A330, A350 | Published |
| Airbus | [Mirabel](https://airframe-flow.com/mirabel/) · CYMX | A220 | Published |
| Airbus | [Mobile](https://airframe-flow.com/mobile/) · KBFM | A220, A320 family | Published |
| Boeing | Renton · KRNT | 737 MAX | Historical backfill in progress |
| Boeing | Everett · KPAE | 767F, 777 / 777X, 737 MAX from Dec 2026 in the registry | Historical backfill in progress |

Boeing counts are provisional while historical coverage is being filled.
The [assembly registry](config/assembly.json) also maps research locations
and programmes for ATR, COMAC, Embraer and UAC, plus additional Airbus and
Boeing lines. Registry inclusion alone gives no assurance of reception.

**[Download two synthetic CSV rows](docs/samples/legs.csv?raw=true)**
· One observed leg per row · `leg_id, date, icao, registration, actype, dep_airport, arr_airport, quality, dep_ts, arr_ts`.
Follow a tail across UTC days, keeping partial legs and unknown destinations visible.

| Daily refresh target | Public in delayed mode | Subscriber pilot |
|---|---|---|
| Weekly ZIP | Seven days after week close | From week close |
| Analysis | Dashboard, coverage, historical Parquet and change data | Earlier comparisons and analyst support |

Publication depends on archive arrivals and successful builds. The delay and
subscriber delivery are staged. No guaranteed uptime or exclusive data rights.
[Read the ODbL buyer guide, API contract and historical comparison](docs/data-access.md)
or [discuss a watchlist](https://airframe-flow.com/contact/).

## What each site shows

Paths below are relative to the airport root. The delayed edition lists
available sites, manufacturers, programmes and coverage status in
`/api/v1/latest.json`. [How to add a line](docs/data-access.md#adding-an-assembly-line).

| Page | Content |
|---|---|
| **Industrial pipeline** (`/pipeline/`) | Test cohorts, ageing, candidate exits, supply routes, watchlists and forecasts. [Methodology and replay](docs/industrial.md) |
| **Overview** (`/`) | Indicator cards, activity chart, event feed |
| **Activity** (`/activity/`) | Daily and monthly test candidates, first observations and applicable logistics activity |
| **Test flights** (`/test-flights/`) | Test candidates inferred from aircraft identity and local flight activity |
| **Aircraft** (`/aircraft/`) | Every observed aircraft; each links to a detail page `/aircraft/<hex>/` with evidence + event timeline |
| **Beluga** (`/beluga/`) | A300-600ST freighter movements |
| **Map** (`/map/`) | Simplified trajectories around the selected airport, one GeoJSON day at a time |
| **Analysis / Methodology / Data** | How it works, and the published datasets |

Hugo renders the site and coverage is embedded in the tier build.
`site.js` fetches the generated JSON under `/data/`. Chart.js and Leaflet are
vendored locally (no runtime CDN).

## Pipeline

```text
discover → download → ingest → aggregate → export → site
           (per day,  (Rust    (classify   (site    (Hugo
            serial)   parse)   + events +  JSON +   static
                       │       metrics)    GeoJSON  build)
                       ▼                       + detail pages)
            daily tier + point tier;
            raw archive deleted after parse
```

The full-year archive is ~1.2 TB, so ingestion is deliberately **serial** and
each day's raw archive is deleted immediately after parsing (peak ~6 GB/day).
The pipeline is resumable — `backfill` skips days that already have a daily tier.

## Requirements

- **Python 3.11+** in a virtualenv with `duckdb polars pyarrow pyyaml requests`
  (the system `python3-venv` here is broken — use `uv venv`).
- **Hugo** (extended, for the site build).
- **Rust** via `mise` (for the trace parser).

```bash
uv venv .venv
uv pip install duckdb polars pyarrow pyyaml requests
```

## Quickstart

```bash
make discover                      # enumerate available 2026 releases
make ingest DATE=2026-12-08        # download + parse one day, free the raw archive
make backfill FROM=2026-11-25 TO=2026-12-09   # process a date range (serial)
make aggregate                     # classify aircraft + detect events + metrics
make export                        # site JSON + trajectory GeoJSON + detail pages
make site                          # build the Hugo site
make serve                         # hugo server on :1314
make validate                      # data-integrity checks (6 gates)
make test                          # Python unit tests
make all                           # aggregate + export + site
```

## Data model

Each airport has its own data directory in [sites.yaml](config/sites.yaml). Paths below illustrate the default site. Each ingested day produces two source tiers.

- **Point tier** (`<date>.points.parquet`, ~2 MB/day) — individual positions
  inside the configured airport geofence (bbox + haversine), for trajectory export and
  spot-checks. Not required to persist long-term.
- **Daily tier** (`<date>.parquet`, ~26 KB/day) — **one row per aircraft per
  day** (15 columns: first/last ts, points, max alt, min distance, new-leg
  count, source mask…). This is what the year loop accumulates; a full year is
  ~9 MB.

`aggregate` joins the daily tiers against `config/classification_rules.yaml`:

- **Registry** (`data/derived/aircraft/registry.parquet`) — per-aircraft
  category (`test_candidate` / `beluga` / `airbus_type` / `boeing_type` / `other`), confidence
  (`CONFIRMED` / `HIGH` / `PROBABLE` / `POSSIBLE` / `UNKNOWN`) and an evidence
  string.
- **Events** (`data/derived/events/events.parquet`) — `first_observation`,
  `repeated_activity`, `test_flight_candidate`, `beluga_movement`.
- **Metrics** — daily/monthly rollups + a data-quality summary.

`export` writes the static JSON (`indicators`, `daily`, `monthly`, `aircraft`,
`events`, `coverage`, `quality`), the per-day trajectory GeoJSON, and one
self-contained detail page per aircraft.

## Rust trace parser

`rust/trace_parser/` parses readsb trace JSON (gzip-inside-`.json`, per the
readsb `README-json.md` schema) with `flate2` + `rayon` + `arrow` + `parquet`
and a hand-rolled JSON cursor. It never materialises the per-point detail dict
and applies the geofence during parse. Verified ~10× faster than an independent
Python implementation on identical input (set-equality of kept points, not just
counts). Run with `mise exec -- cargo …`.

## Trajectories & detail pages

- **Trajectories** (`scripts/processing/export_trajectories.py`) segment the
  point tier into flights (`new_leg` flag or >15 min gaps), Douglas-Peucker
  simplify (~40 m), cap at 250 pts/track, and emit one GeoJSON per day. The map
  loads a single day at a time.
- **Detail pages** (`scripts/processing/generate_aircraft_pages.py`) embed each
  aircraft's full record + complete event history into a self-contained static
  page at `/aircraft/<hex>/` (no runtime fetch).

## Tests & validation

- `make test` — stdlib `unittest` suite for the pure geometry/event helpers
  (`tests/`). pytest is unavailable in this environment (PEP 668).
- `make validate` — six integrity gates: daily tiers present, registry schema,
  metrics coverage, event→registry resolution, and a data-quality summary.

## Limitations

- ADS-B is surveillance data, not a production record; coverage gaps and
  receiver geometry affect what is observed.
- Classification is heuristic (registration prefix, callsign pattern, proximity,
  altitude); confidence reflects that.
- The published window depends on ingested days and the selected tier. Full flight-leg reconstruction requires reprocessing older summaries.

## License & attribution

Two licences apply, because this repository holds two different kinds of thing:

- **Code** (pipeline, parser, site, tests) — **MIT**. See [`LICENSE`](LICENSE).
- **Derived data** (aggregates, registry, events, O/D, exported JSON/CSV) —
  **ODbL 1.0**, inherited from the source archive.

> Contains information from the **adsb.lol historical archive**
> (`globe_history_2026`), made available under the **Open Database License
> (ODbL) v1.0** — https://www.adsb.lol/docs/open-data/historical

Figures reproduced from Airbus publications and Toulouse-Blagnac traffic
releases are third-party published figures, reproduced for reference only and
relicensed by neither licence. Full details, including what ODbL share-alike
requires of you, are in [`LICENSE-DATA.md`](LICENSE-DATA.md).

This is an independent research project, not affiliated with or endorsed by
any monitored manufacturer or airport.

## Weekly downloads

See [weekly archives and the paid-access rollout](docs/weekly-archives.md) for separate subscriber and seven-day-delayed public ZIPs. Run `python3 scripts/weekly_archives.py` after `make tiers`. Publication mode is opt-in.

## Daily archive rollover

The publisher's `scripts/daily_update.sh` (or `make daily-update`) refreshes
the current UTC archive year and, starting in 2027, the previous year. This
picks up late December releases after the rollover. New years use
`release_inventory-YYYY.json`; the original 2026 inventory keeps its name.
During January 1–14, a not-yet-created new-year archive is pending if no
inventory exists yet. Other discovery failures stop the run.

After updating the publisher checkout, run `scripts/daily_update.sh --dry-run`
there to verify eligible archive dates. This refreshes manifests but does not
ingest, build, or publish. After the first January archive is published,
verify its observation date in the published daily dataset; a successful
Pages deploy by itself does not prove that new data arrived.

## GitHub Pages

[The Pages site](https://alx.github.io/airframe-flow/) deploys from
`.github/workflows/pages.yml` on pushes to main, daily at 05:37 UTC, and on
manual dispatch. Keep the Pages source set to **GitHub Actions**.

The workflow publishes the rolling multi-site bundle — the portal at the root
plus one subfolder per built site — from the
`toulouse-build` release in `alx/girard-davila.net`. The bundle is pre-built by
the publisher. With AIRFRAME_NATIVE_RELEASE=1 Pages reads the verified data-v1 release here instead. See [cutover](docs/data-access.md#release-cutover). Each build reads the repository Pages
custom domain. With no domain it preserves the project prefix. With
`airframe-flow.com` it rebases web links and metadata in the extracted copy.
The shared release, data downloads and girard-davila.net mirror stay unchanged.
A deploy refreshes the UI immediately. New observations depend on the upstream
ingest and release job. The pipeline view needs a release containing
`data/industrial.json`.

Reproduce the Pages build with Python 3.12 on PATH (the builder is stdlib-only;
Hugo is not needed).

```sh
gh release download toulouse-build --repo alx/girard-davila.net --pattern toulouse-airbus-monitoring.tar.gz
python scripts/build_pages.py toulouse-airbus-monitoring.tar.gz
```

The default output in `dist/pages/` expects the `/airframe-flow/` prefix.
To preview the domain root from the same release, run

```sh
python scripts/build_pages.py toulouse-airbus-monitoring.tar.gz --domain airframe-flow.com
python -m http.server 8000 --directory dist/pages
```

### Switch GitHub Pages to airframe-flow.com

1. Verify the domain under the owner account and keep GitHub Actions as the
   repository Pages source. Preview the root build before switching.
2. Save `airframe-flow.com` in repository Settings → Pages. Immediately run
   [the Pages workflow](https://github.com/alx/airframe-flow/actions/workflows/pages.yml) on main. A settings
   change alone does not guarantee a rebuild. No CNAME file is required.
3. Point the apex A records at [GitHub Pages](https://docs.github.com/en/pages/configuring-a-custom-domain-for-your-github-pages-site/managing-a-custom-domain-for-your-github-pages-site)
   and the www CNAME at `alx.github.io`. Enable HTTPS enforcement once ready.
4. Check the home page, `/toulouse/map/` (including a shared date), Mirabel
   and Mobile. Verify CSS, scripts and data requests load from the root and
   the mirror still works under `/airframe-flow/`.

To roll back, remove or repoint the Pages DNS records before clearing the
custom domain, then run the workflow again for the original project URL.

## Multi-manufacturer research preview

The [assembly airport guide](docs/assembly.md) describes the research phases. Use `python scripts/processing/assembly.py --probe` for a
dated reception check. The experimental archive audit is separate from the
published site metrics and does not change the default download or build scope.
