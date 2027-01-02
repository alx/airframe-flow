# Airframe Flow email operations

[Newsletter workflow](https://github.com/alx/airframe-flow/actions/workflows/newsletter.yml)
runs on GitHub-hosted runners. The publisher needs no new service. The production
Pages build validates the public bundle, generates newsletter.json from its
published aggregates and keeps the original sample request separate. No contact
database, key or subscriber-only archive goes into that feed.

## Setup

1. Set the repository Actions secret BREVO_KEY from a trusted terminal. Keep
   the existing key out of workflow inputs, variables, logs and git. From
   lamai270 with authenticated gh and repository administration access run

   ```bash
   python3 - <<'PY'
   from pathlib import Path
   import subprocess
   lines = (Path.home()/".config/airframe-flow/brevo.env").read_text().splitlines()
   key = next(x.partition("=")[2].strip() for x in lines if x.startswith("BREVO_KEY="))
   if not key:
       raise SystemExit("Empty BREVO_KEY")
   subprocess.run(["gh", "secret", "set", "BREVO_KEY", "-R", "alx/airframe-flow"],
                  input=key, text=True, check=True)
   PY
   ```

2. Run Brevo newsletter on main in check mode. This only reads the sender and
   list metadata. Verify the list names in Brevo as well. If the account uses
   IP restrictions, check the authorized runner policy before enabling delivery.
3. Leave BREVO_FORM_URL unset for the embedded multi-list form. Test one
   choice and a combination with fresh addresses. After double confirmation
   verify only selected lists are added (5 weekly, 6 risk, 7 anomalies).
   Check unsubscribe and the sender. The workflow verifies sender and list
   access via GET but cannot verify form settings.
4. Only set BREVO_FORM_URL to replace the default with another verified
   multi-list form offering those same choices. Redeploy after any change.
   The Pages build serves the current privacy notice at /privacy/ for Brevo
   footers. Use /briefing/, /delivery-risk/ and /production-anomalies/ after
   confirmation. These redirect to the Toulouse briefing, pipeline and activity
   pages respectively. The canonical sitemap keeps the original URLs.
5. Run the newsletter workflow in preview mode. Download newsletter-preview
   from the run, inspect all three HTML files, and verify the newsletter and sample forms.
   The one-time sample uses a separate Brevo form for list 8. The Pages
   build embeds the newsletter and links Free sample directly to the hosted form.
   Preview and check modes cannot send campaigns.
6. Only after approving live delivery, set Actions variable BREVO_LIVE to yes.
   This enables the weekly campaign only by default. Alerts also require
   BREVO_ALERTS_LIVE=yes and the deployed multi-list form.
   Remove BREVO_LIVE to disable future sends. Check pending runs and Brevo
   for already queued campaigns. No Stripe, private Radar service or VPS is used.

## Schedule and safeguards

- Monday 08:00 Europe/Paris targets the latest seven published days. GitHub may
  delay scheduled workflows. A missing forecast is omitted.
- Successful production Pages runs check daily signals. A rise in aged inventory
  between consecutive full, undisrupted days is a site-wide risk proxy. Unusual
  activity uses the published statistical flags on the cutoff date. Empty alerts
  are suppressed. These are aggregate signals, not individual watchlists.
- Delivery rejects future dates and data older than two days (nine in delayed
  mode). Check the public cutoff if delivery stops.
- The verified sender is Airframe Flow - Briefing <briefing@airframe-flow.com>.
  Each issue uses a Brevo marketing campaign with one list and a managed
  unsubscribe link. Requests are serialized. SQLite records reservations in
  the run artifact for 30 days. Across runners, Brevo campaign names are the
  durable duplicate check, including drafts. Do not rename or delete campaigns.
  An ambiguous send or abandoned draft requires manual review in Brevo before
  retrying. Check the campaign report for actual delivery.
- A manual check does not verify campaign write permissions or quotas. Never
  run another delivery scheduler against the same lists.

## Revision alerts

The Pages build compares reviewed Airbus reports with the last published
newsletter.json. The initial build establishes a
silent baseline. The build retries a failed public read and stops if the
baseline cannot be fetched. Local previews stay offline unless explicitly
run with --track-revisions.

* List 6 receives changes to delivery date, site, registration or destination
  for a known MSN, plus late reports dated on or before the previous cutoff
  for aircraft with a previously tracked first flight.
* List 7 receives revised MSN or registration for the same first-flight date,
  site and test registration. Changed anchors, missing and ambiguous reports
  are not treated as corrections. Lists 5 and 8 receive neither campaign.
* The public feed retains the last known values and 90 days of revision
  batches. Detection is the UTC build time, not the source publication time.
  The first baseline cannot reconstruct earlier decisions. Reports do not
  confirm acceptance, financing or title transfer.
* Each topic batch has its own Brevo campaign name. The existing alert gates
  apply. The current and previous Paris calendar days are eligible for retry
  with duplicate checks, including on same-cutoff redeploys. The usual data
  freshness check also applies. Inspect revision previews when changes exist.

Revision emails link to the [versioned evidence archive](evidence.md).
The 90-day retention limit applies to the email queue. Archive history is
carried forward separately. Review archive isolation before switching tiers.
