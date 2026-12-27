# Delivery Risk Radar pilot

Keep the rollout draft until staging passes and the repository owner approves
the exact head commit. No production account, DNS record, price, mailing or
server is created by this change.

## Trust boundary

Hugo and both public hosts receive the delayed edition only. The publisher
validates the actual tarball even with weekly archives off. Pages checks it
again. Retire old full-data releases, caches and any public subscriber path.
The other site's deploy workflow lives in alx/girard-davila.net and should
independently run the same validator before extraction. No change here can
recall historical downloads. Review publicly committed reference feeds too.

Keep raw ADS-B processing on the current publisher. Use a separate HTTPS
origin on an OVHcloud VPS for the dashboard, REST and Streamable HTTP MCP.
For a pilot, start with 2 vCPU, 4 GB RAM and 40 GB SSD, monitor utilisation
and test restore before accepting sensitive portfolios. SQLite WAL is for
one machine and low concurrency. Move to a managed database before scaling
writers or requiring failover. Encrypt storage and off-site backups. Never
mount dist/subscriber, the private inbox, checkout or database in a web root.

The only account identifier is the verified email. Browser sessions last
12 hours and require same-origin writes. Each request checks the stored
subscription and expiry. Enterprise tokens grant read access to that account's
financial scenarios too. Only issue them to trusted clients. Rotation revokes
the old token. This pilot uses bearer-capable clients, without interactive MCP
OAuth discovery, team seats, SSO or MFA.

| Plan | Incremental access |
| --- | --- |
| Public | Delayed Hugo, aggregate forecast accuracy, free sample |
| Verified | Mailing preferences and checkout |
| Analyst | Programme pace, two adjacent 28-day periods |
| Professional | Aircraft evidence, forecasts, watchlists with zero amounts, risk and anomaly emails |
| Portfolio | Private CSV, capital and rent scenarios in USD |
| Enterprise | REST, MCP and operator-provisioned signed webhook |

## Install on an isolated staging host

Use a dedicated unprivileged radar system user, a root-owned checkout of the
PR head at /opt/airframe-flow, Python 3.12 with venv, Caddy and systemd.
Restrict inbound access to HTTPS, HTTP for certificate issuance and managed SSH.
Run from the checkout as administrator.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r radar/requirements.txt
.venv/bin/python -m unittest radar.test_service
install -m 600 radar/deploy/environment.example /etc/radar.env
install -m 644 radar/deploy/*.service radar/deploy/*.timer /etc/systemd/system/
install -d -o root -g radar -m 0750 /srv/radar-inbox
```

Set ORIGIN and the Caddy hostname to the same real DNS name without a path.
Integrate radar/deploy/Caddyfile into the host configuration and validate
before reloading. Set REVISION from git rev-parse HEAD on the full rollout branch. Generate LOGIN_SECRET
with a secret manager or openssl rand -hex 32. Keep secrets in the root-only
environment file. Use distinct test and live environments. Do not copy test
databases to production. Set the following provider values.

* Brevo uses a verified sender and three active transactional template IDs.
  LOGIN renders params.code. RISK and ANOMALY render params.day, params.count
  and params.url with a preferences link. Configure three distinct list IDs.
  The signed-in form records consent and updates Brevo list membership.
  Configure the weekly campaign in Brevo on the briefing list. Configure no
  duplicate risk campaigns there. The service sends those on forecast changes
  and flagged cohorts. A failed list sync needs a preferences retry. Review
  suppression, unsubscribe handling and privacy notices before launch.
* FORMSPREE_ID is a dedicated public form ID. Restrict its domain and verify
  the receiver. Sample fulfilment is manual. No newsletter enrolment occurs.
* Configure four distinct recurring Stripe Price IDs, Checkout, a billing
  portal allowing changes between those prices and a webhook at /stripe.
  Subscribe to customer.subscription.created, updated, deleted, paused and
  resumed, checkout.session.completed, invoice.paid and invoice.payment_failed.
  Use the endpoint signing secret and matching API key. The service checks
  Stripe's current subscriptions, not the success redirect. Reconciliation
  runs hourly. Test cancellation, duplicate events, late payments and portal
  changes. Enable BILLING_ENABLED=1 only for sandbox testing or an approved
  live launch. Prices are displayed at Stripe and never hard-coded.
* Optional WEBHOOK_TARGETS is a JSON object keyed by verified customer email.
  Each entry has url and secret. Provision only approved public HTTPS hosts
  with independent high-entropy secrets of at least 32 characters. Restrict
  egress. Verify X-Radar-Signature as HMAC-SHA256 hex over raw bytes and
  deduplicate Idempotency-Key. Events follow the account's alert selections.
  Retries are at least once within the issue day. Alert on job failures.

## Private daily handoff

Set RADAR_EXPORT on the publisher to an absolute file outside the repository
in a private directory. The daily job runs scripts/processing/radar_export.py
after the aircraft probability refresh and validation. If using the optional local archive, see [publisher instructions](radar-archive.md). Never transfer the local database over an existing customer database. Transfer the resulting feed.json
only after successful validation. Use a restricted SSH/SFTP account with
write access only to a staging directory. Promote atomically on the VPS to
/srv/radar-inbox/feed.json with owner root, group radar and mode 0640.
Provision this transfer separately. No inbound upload API is needed.

```sh
systemctl daemon-reload
systemctl enable --now radar.service radar-refresh.timer
systemctl start radar-refresh.service
journalctl -u radar-refresh.service
```

The first accepted UTC issue is frozen. Later refreshes retry alerts. SQL
triggers prevent application edits and deletes. This is not tamper-proof
storage. Retain versioned immutable backups using SQLite's online backup API.
Monitor /ready after the daily publication window, disk, stale inputs and
mail failures. Until the day's issue arrives, the UI labels old observations
and pauses financial scenarios. Review retention and account deletion before
a live pilot. To roll back, disable checkout and the timer, remove
HUGO_RADAR_ORIGIN, restore the previous application and preserve the DB.
Continue publishing only validated public bundles.

## Evidence and model

The identifier is maker|programme|MSN. Import dated first flights and reported
deliveries from the existing reference source and supplemental assembly labels.
Reject conflicting records and future data. The timeline displays only sourced
milestones. Do not infer completion of paint, acceptance or a delivery from
radio silence. The publisher must have matching production ADS-B checks and
fresh, continuous reports. Stale or missing evidence produces unknowns.

The experimental daily survival model conditions on age through the reporting
cutoff and uses matching site, programme and coverage. Each additional day
requires at least ten peers with follow-up still at risk. The forecast includes
up to three days of reporting lag. Stop at insufficient support. Report the
first date with cumulative probability at least 50% and supported 7, 14, 30
and 60 day probabilities. Scores use subsequent matching coverage and measure
reported delivery, not contract performance. Repeated forecasts are correlated.
Verify calibration and false-alert rates before selling predictions.

Flag at least three matched aircraft older than twice the historical median
(minimum threshold 14 days, 10 prior outcomes) alongside a fall of at least
25% from five or more prior deliveries. This describes co-occurrence only.
Never infer an engine fault or supplier cause from this rule.

CSV columns are id,due,capital_usd,rent_usd_day. Use ISO dates and exact
register IDs. A valid import replaces the account's book. An added delay
shifts the median and on-time probability for outstanding aircraft. Capital
counts late and at-risk outstanding contracts. Rent uses positive median
or reported delay times daily rent. Unknown dates are excluded, with counts.
This is a scenario, not an appraisal or audited financial exposure.

## Machine access and verification

Send Authorization with Bearer and the issued token to /mcp/ or GET
/api/v1/{tool}. The same read-only functions are available on both.

| Tool | Parameters |
| --- | --- |
| get_aircraft_status, predict_delivery, get_prediction_evidence | aircraft_id |
| get_inventory_ageing | optional airport and offset |
| compare_production_rates, detect_production_anomalies | none |
| get_forecast_revisions | since, ISO date |
| get_delivery_risk | optional extra_days, 0 to 180 |

The public /scorecard contains aggregate accuracy only. Follow LICENSE-DATA.md.
Review the right to redistribute each external feed and required attribution
and database availability before launch. Keep private customer inputs separate.

## Merge control

The private PRs are stacked in this order.

1. Provider clients and readiness workflow (#45)
2. Sign-in, billing and subscriber pages (#46)
3. Portfolios and scenarios (#47)
4. MCP and REST (#48)
5. This staging and publication change

Merge the independent archive (#44) first. Preserve parent commits with merge
commits. For each private PR, retarget to main after its predecessor lands,
check the delta and rerun CI. Do not merge a child into an unmerged parent.
If a squash changes ancestry, rebase the child with only its own commits
and repeat staging review. The portal demo, benchmark and sample request
can ship separately. Any previous public full-data bundles must be handled
during migration.

Require **Radar infrastructure readiness**, **Radar service tests** and
existing CI in the main ruleset, with bypass disabled. The rollout check
runs on radar-stage/ branches. Deploy the complete stack from this last
branch on staging. Confirm anonymous denials, provider sandbox round trips,
isolation between accounts, data rights, live forecast support, independent
restore and the public-only bundle on both hosts. Check the reviewed head
is included in the deployed revision with git merge-base --is-ancestor.

Set GitHub repository variables RADAR_ORIGIN to the HTTPS origin and
RADAR_STAGED_SHA to the complete staged revision. After review set
RADAR_APPROVED_SHA to the exact 40-character head of the **one** PR being
considered. Rerun its readiness job. The job checks approval, staging
revision, current UTC issue, support for at least one 30-day forecast
and anonymous API/MCP denials. Verify ancestry manually, as the job only
checks those two SHA values against the PR and service respectively.
A changed PR head needs new approval. Keep the final switch in draft until
the full release has passed operator review. Clear approvals after rollout.

Only then enable HUGO_RADAR_ORIGIN on the publisher for the subscriber link.
Public demo and one-off sample access do not depend on that variable.
No auto-merge or live billing is enabled.
