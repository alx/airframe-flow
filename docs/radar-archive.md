# Start a local prediction history

No account service or VPS is required. The default publisher stays unchanged.
For an opt-in archive, add the following to the daily publisher environment,
using a private directory outside the checkout and all web roots.

```sh
install -d -m 700 "$HOME/.local/state/airframe-radar"
export RADAR_EXPORT="$HOME/.local/state/airframe-radar/feed.json"
export RADAR_ARCHIVE="$HOME/.local/state/airframe-radar/history.db"
```

The validated daily job replaces the private feed and freezes the first issue
of each UTC day. Both variables are needed to record history. Setting only
RADAR_EXPORT produces a transport file. An opted-in export error stops the
job before publication. Retry on the same UTC day without rewriting history.
Back up the database using SQLite's online backup API. The triggers prevent
application edits, not tampering by a database administrator.

The identifier combines maker, programme and serial. Reports establish the
first flight and delivery dates. Matching ADS-B evidence, reporting lag of at
most three days and at least ten peers still at risk per day are required
for predictions. Daily conditional survival uses observed age and the same
site, programme and coverage. The median is the first date when cumulative
probability reaches 50%. The 7, 14, 30 and 60 day scores settle only when
matching reports reach each cutoff. The outcome is reported delivery.
Serials without support stay unknown. A score of zero supported aircraft in
the log is a coverage issue, never a forecast of zero deliveries.

The experimental anomaly rule combines three aged matched aircraft with a
25% or greater decline in reported deliveries across two 28-day periods.
This describes co-occurrence and does not establish a cause. No per-aircraft
evidence, estimates or private files are added to the public site.

## Audit identification and delivery accuracy

The built-in scorecard compares daily predictions with later reports from the
publisher feed. For an independent check, run this read-only command against
the same frozen archive. Keep the review file alongside the private database.

```sh
python -m radar.accuracy "$RADAR_ARCHIVE" "$(dirname "$RADAR_ARCHIVE")/reviews.json"
```

Start with an empty JSON array to measure match coverage. For a representative
sample, select serials from the feed before inspecting predicted addresses or
probabilities. Include unmatched aircraft. Verify the manufacturer, programme,
serial, airport, first-flight date and **address on that date** from independent
records. Test registrations and addresses may be reused. Record one row per
serial key. This example is synthetic.

```json
[
  {
    "id": "Airbus|A350|123",
    "airport": "LFBO",
    "first": "2026-01-01",
    "hex": "abc123",
    "source": "Independent first-flight record A and handover ledger B",
    "known_on": "2026-02-20",
    "through": "2026-02-19",
    "delivered": "2026-02-05"
  }
]
```

Use the date evidence was available for `known_on`. Omit both `through` and
`delivered` for identity-only checks. Set `through` only for complete delivery
follow-up from first flight through that date inclusive. An absent delivery
then explicitly confirms no delivery by that date. Never infer this from a
missing press article, a ferry flight or ADS-B silence. Cite traceable records.
The command rejects exact reuse of a frozen first-flight source, but reviewers
must verify independence and completeness.

- Identity covers serials seen active at least once. Match rate counts those
  ever assigned an address. Precision checks the first assigned address, airport
  and first date among reviewed matches. Read it alongside review coverage.
- Each horizon uses the first supported frozen forecast per serial. The address
  on that issue must also agree with the review. The event matches the survival
  model, after the feed cutoff through issue date plus the horizon inclusive,
  including the reporting lag. A prior delivery invalidates the forecast.
- Only completed UTC windows with full follow-up count. Exclusions explain the
  difference between supported and scored counts. Compare mean probability with
  delivered rate. Brier is mean squared probability error (0 perfect, 1 worst).
  Null means no eligible sample. Results describe the reviewed sample only.

The command prints aggregates only. It needs real publisher history and
independent reviews to estimate performance. Keep separate archives per model.
