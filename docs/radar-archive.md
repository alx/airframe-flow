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
