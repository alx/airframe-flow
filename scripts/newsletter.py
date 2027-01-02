"""Airframe Flow public email editions. Preview unless explicitly activated."""
import argparse
from datetime import date, datetime, timedelta
from html import escape
import json
import os
from pathlib import Path
import re
import sqlite3
import time
from urllib.error import HTTPError
from urllib.request import build_opener, HTTPRedirectHandler, Request
from zoneinfo import ZoneInfo

if __package__:
    from . import revisions
else:
    import revisions

SITE = "https://airframe-flow.com/"
LISTS = {"briefing": 5, "risk": 6, "anomaly": 7}
SENDER = {"name": "Airframe Flow - Briefing", "email": "briefing@airframe-flow.com"}
TITLES = {"briefing": "Weekly production briefing", "risk": "Delivery risk watch",
          "anomaly": "Unusual industrial activity"}
AIRPORTS = ("toulouse", "mirabel", "mobile")


def snapshot(root):
    """Use only the edition being published. Never read the private Radar archive."""
    portal = (root / "index.html").read_text()
    estimate = re.search(r'<h3>Airbus</h3><div class="?value"?><strong>([0-9]+)</strong> aircraft',
                         portal.partition('signals forecasts')[2].partition('</article>')[0])
    rows = {k: [] for k in LISTS}
    dates = set()
    tiers = set()
    airports = AIRPORTS + (("hamburg",) if (root / "hamburg/data/industrial.json").exists() else ())
    for site in airports:
        def read(name):
            return json.loads((root / site / "data" / (name + ".json")).read_text())

        brief, industry = read("briefing"), read("industrial")
        window = next(w for w in read("economic-brief")["windows"] if w["days"] == 7)
        day = date.fromisoformat(industry["as_of"])
        dates.add(day)
        tiers.add(industry["tier"])
        stamp = day.isoformat()
        if window["end"] != stamp or brief["window"]["to"] != stamp:
            raise ValueError(f"{site}: inconsistent briefing dates")
        metrics = {m["key"]: m for m in window["metrics"]}
        tests = metrics["test_flight_candidates"]
        daily = {r["date"]: r for r in industry["daily"]}
        current = daily.get(stamp, {})
        prior = daily.get((day - timedelta(days=1)).isoformat(), {})
        lines = []
        if window["usable"] >= window["required"] and tests["current"] is not None:
            lines.append(f"Candidate test aircraft-days: {tests['current']} "
                         f"(prior week: {tests['prior']}).")
        else:
            lines.append("Weekly comparison unavailable due to coverage.")
        lines.append(f"Newly observed aircraft: {brief['newly_observed']}.")
        if current.get("coverage") == "full" and not current.get("disrupted"):
            lines.append(f"Active pipeline: {current['active']}. Aged: {current['aged']}.")
            if (prior.get("coverage") == "full" and not prior.get("disrupted")
                    and current["aged"] > prior["aged"]):
                rows["risk"].append([site, f"Aged inventory rose from {prior['aged']} "
                                     f"to {current['aged']} in one day. Review possible delays."])
        else:
            lines.append("Pipeline coverage incomplete.")
        rows["briefing"].append([site, " ".join(lines)])
        for event in read("anomalies")["anomalies"]:
            if event["date"] == stamp:
                rows["anomaly"].append([site, event["description"]])
    if len(tiers) != 1 or not tiers <= {"public", "subscriber"}:
        raise ValueError("Check publication tiers")
    if len(dates) != 1:
        raise ValueError("Airports have different observation cutoffs")
    return {"date": dates.pop().isoformat(), "rows": rows,
            "forecast": int(estimate[1]) if estimate else None,
            "delayed": tiers.pop() == "public",
            "signup": 'data-brevo="topics"' in portal or 'data-brevo="briefing"' in portal,
            "alerts_signup": 'data-brevo="topics"' in portal or all(
                f'data-brevo="{topic}"' in portal for topic in LISTS)}


def safe_text(value):
    return escape(str(value)).replace("{", "&#123;").replace("}", "&#125;")


def revision_body(batch):
    def describe(record):
        day, msn, site, reg, destination = record
        return safe_text(f"{day} · Airbus MSN {msn} · {reg} · {site.title()}"
                         + (f" to {destination}" if destination else ""))

    body = "<p>Review any plans that relied on the earlier record. A report alone does not confirm legal handover.</p>"
    for row in batch["rows"]:
        link = row["link"]
        if link != revisions.SOURCE and not re.fullmatch(r"(?:airframes/airbus/[0-9]+|evidence/AF-[A-F0-9]{16}/v[1-9][0-9]*)/", link):
            raise ValueError("Unexpected revision link")
        old = row["before"]
        before = (describe(old["value"]) + " (tracked since " + safe_text(old["seen"]) + ")"
                  if old else "No delivery report in the previous edition")
        label = "Late report" if not old else "Correction"
        if batch["topic"] == "anomaly":
            label += " · " + safe_text(row["key"].split("/")[-1])
        body += (f'<h2>{label}</h2><p>Before · {before}<br>Now · {describe(row["after"])}</p>'
                 f'<p><a href="{SITE}{link}">Review evidence</a></p>')
    return body + "<p>Source · Phil’s Airline Fleet News. Dates in the records refer to reported events.</p>"


def render(data, topic, batch=None):
    day = date.fromisoformat(data["date"])
    period = str(day)
    forecast = ""
    if topic == "briefing":
        period = f"{day - timedelta(days=6)} to {day}"
        if data["forecast"] is not None:
            forecast = (f"<p>Worldwide Airbus outlook for the next 30 days: "
                        f"<b>{int(data['forecast'])} aircraft</b> at recent delivery rates. "
                        "Experimental estimate, not a confirmed delivery count.</p>")
    title = TITLES[topic]
    if batch:
        title = revisions.TITLES[topic]
        period = datetime.fromisoformat(batch["at"]).strftime("Detected %Y-%m-%d %H:%M")
    subject = f"Airframe Flow | {title} | {period}"
    body = revision_body(batch) if batch else ""
    for site, detail in ([] if batch else data["rows"][topic]):
        if site not in (*AIRPORTS, "hamburg"):
            raise ValueError("Unexpected airport")
        safe = safe_text(detail)
        body += (f'<h2 style="font-size:19px"><a href="{SITE}{site}/briefing/">'
                 f'{site.title()}</a></h2><p>{safe}</p>')
    html = f"""<!doctype html><html lang="en"><meta charset="utf-8"><body>
<main style="max-width:620px;margin:auto;padding:20px;font:16px/1.55 Arial;color:#12304a">
<a href="{SITE}">AIRFRAME FLOW</a><h1>{title}</h1><p>{period} UTC</p>
{forecast}{body or '<p>No new signals. This edition will not be sent.</p>'}
<hr><p>ADS-B observations from adsb.lol (ODbL). Coverage varies. First sightings,
inventory age and unusual activity do not prove manufacture, delay or delivery.</p>
<p>Airframe Flow - Briefing · briefing@airframe-flow.com<br>
<a href="{SITE}toulouse/privacy/">Privacy</a> · <a href="{{{{ unsubscribe }}}}">Unsubscribe</a></p>
</main></body></html>"""
    return subject, html


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def api(path, payload=None):
    req = Request("https://api.brevo.com/v3/" + path,
                  data=json.dumps(payload).encode() if payload is not None else None,
                  headers={"api-key": os.environ["BREVO_KEY"], "Content-Type": "application/json"})
    try:
        with build_opener(NoRedirect).open(req, timeout=25) as response:
            return json.loads(response.read() or b"{}")
    except HTTPError as exc:
        raise SystemExit(f"Brevo HTTP {exc.code} on {path.split('?')[0]}") from None


def check():
    if not os.getenv("BREVO_KEY"):
        raise ValueError("Set the BREVO_KEY Actions secret first")
    senders = api("senders")["senders"]
    if not any(s["email"] == SENDER["email"] and s.get("active") for s in senders):
        raise ValueError("Briefing sender is not active")
    for topic, number in LISTS.items():
        listing = api(f"contacts/lists/{number}")
        if listing["id"] != number:
            raise ValueError("Unexpected Brevo list")
        print(f"{topic}: list {number} accessible")
    print("Sender active and all lists accessible.")


def exists(name):
    # Brevo is the cross-run ledger on ephemeral GitHub-hosted runners.
    offset = 0
    while True:
        page = api(f"emailCampaigns?limit=100&offset={offset}&excludeHtmlContent=true")
        campaigns = page.get("campaigns", [])
        if any(c["name"] == name for c in campaigns):
            return True
        offset += len(campaigns)
        if offset >= page["count"]:
            return False
        if not campaigns:
            raise ValueError("Incomplete campaign history")


def deliver(data, topic, today, db, batch=None):
    day = date.fromisoformat(data["date"])
    if batch:
        if topic not in revisions.TITLES or topic != batch["topic"] or not batch["rows"]:
            raise ValueError("Invalid revision audience")
        if not 0 <= (today - datetime.fromisoformat(batch["at"]).astimezone(
                ZoneInfo("Europe/Paris")).date()).days <= 1:
            return
    elif not data["rows"][topic]:
        return
    if not 0 <= (today - day).days <= (9 if data["delayed"] else 2):
        raise ValueError("Refusing stale or future observations")
    edition = today.strftime("%G-W%V") if topic == "briefing" else day.isoformat()
    name = f"airframe-flow-{topic}-{edition}"
    if batch:
        name = f"airframe-flow-revisions-{topic}-{batch['id']}"
    db.execute("CREATE TABLE IF NOT EXISTS editions (name TEXT PRIMARY KEY, campaign INTEGER, state TEXT)")
    if db.execute("SELECT 1 FROM editions WHERE name=?", (name,)).fetchone() or exists(name):
        print(f"Already reserved: {name}")
        return
    subject, html = render(data, topic, batch)
    with db:
        db.execute("INSERT INTO editions VALUES (?, NULL, 'creating')", (name,))
    campaign = int(api("emailCampaigns", {
        "sender": SENDER, "name": name, "subject": subject,
        "htmlContent": html, "recipients": {"listIds": [LISTS[topic]]},
    })["id"])
    with db:
        db.execute("UPDATE editions SET campaign=?, state='draft' WHERE name=?", (campaign, name))
    print(f"{name}: created draft {campaign}. Inspect Brevo if delivery is interrupted.")
    api(f"emailCampaigns/{campaign}/sendNow", {})
    with db:
        db.execute("UPDATE editions SET state='requested' WHERE name=?", (name,))
    print(f"{name}: send requested")


def published():
    # A cached pre-deployment edition can lose a correction on a same-day rebuild.
    for attempt in range(3):
        try:
            url = SITE + "newsletter.json?edition=" + str(time.time_ns())
            with build_opener(NoRedirect).open(url, timeout=30) as response:
                return json.load(response)
        except OSError:
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, help="Build and preview a local Pages bundle")
    parser.add_argument("--track-revisions", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--send", choices=("briefing", "alerts"))
    args = parser.parse_args()
    if args.check:
        return check()
    out = Path("newsletter-preview")
    out.mkdir(exist_ok=True)
    if args.root:
        if args.send:
            parser.error("Local bundles are preview only")
        data = snapshot(args.root)
        if args.track_revisions:
            revisions.update(args.root, data, published(), datetime.now(ZoneInfo("UTC")))
        (args.root / "newsletter.json").write_text(json.dumps(data, ensure_ascii=False))
    else:
        data = published()
    for batch in data.get("revisions", []):
        if date.fromisoformat(batch["at"][:10]) >= datetime.now(ZoneInfo("UTC")).date() - timedelta(days=1):
            _, html = render(data, batch["topic"], batch)
            (out / f"revision-{batch['id']}.html").write_text(html, encoding="utf-8")
    for topic in LISTS:
        subject, html = render(data, topic)
        (out / f"{topic}.html").write_text(html, encoding="utf-8")
        print(subject, len(data["rows"][topic]), "entries")
    if args.send:
        if os.getenv("BREVO_LIVE") != "yes":
            raise SystemExit("Delivery disabled")
        if not data.get("signup"):
            raise SystemExit("Deploy the hosted subscription form before enabling sends")
        if args.send == "alerts":
            if os.getenv("BREVO_ALERTS_LIVE") != "yes":
                raise SystemExit("Alerts disabled")
            if not data.get("alerts_signup"):
                raise SystemExit("Deploy both alert signup links or a multi-list form")
        check()
        db = sqlite3.connect(out / "history.sqlite")
        today = datetime.now(ZoneInfo("Europe/Paris")).date()
        for topic in (["briefing"] if args.send == "briefing" else ["risk", "anomaly"]):
            if args.send == "alerts":
                for batch in data.get("revisions", []):
                    if batch["topic"] == topic:
                        deliver(data, topic, today, db, batch)
            deliver(data, topic, today, db)


if __name__ == "__main__":
    main()
