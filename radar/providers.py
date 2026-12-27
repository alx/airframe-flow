"""Outbound integrations. No customer can choose a server-side destination."""

import hashlib
import hmac
import json
import os
import time

import httpx
import stripe

from .engine import latest
from .store import connect, level, today

env = os.environ
TOPICS = {
    "briefing": "Weekly production briefing",
    "risk": "Watchlist revisions",
    "anomaly": "Production anomalies",
}
PLANS = ["Free", "Analyst", "Professional", "Portfolio", "Enterprise"]


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def brevo(path, payload):
    result = httpx.post(
        "https://api.brevo.com/v3/" + path,
        json=payload,
        headers={"api-key": env["BREVO_KEY"]},
        timeout=10,
    )
    result.raise_for_status()


def message(email, template, **params):
    brevo(
        "smtp/email",
        dict(
            to=[dict(email=email)],
            templateId=int(env["BREVO_" + template]),
            params=params,
        ),
    )


def preferences(email, topics):
    lists = {k: int(env["BREVO_LIST_" + k.upper()]) for k in TOPICS}
    if len(set(lists.values())) != len(lists):
        raise ValueError("distinct topic lists required")
    # Verified account, explicit selections only. Never reset emailBlacklisted.
    from urllib.parse import quote

    brevo("contacts", dict(email=email, updateEnabled=True))
    changes = dict(
        listIds=[v for k, v in lists.items() if k in topics],
        unlinkListIds=[v for k, v in lists.items() if k not in topics],
    )
    httpx.put(
        "https://api.brevo.com/v3/contacts/" + quote(email, safe=""),
        headers={"api-key": env["BREVO_KEY"]},
        timeout=10,
        json={k: v for k, v in changes.items() if v},
    ).raise_for_status()


def prices():
    return [env["STRIPE_PRICE_" + name.upper()] for name in PLANS[1:]]


def reconcile(db, customer):
    """Refresh authoritative Stripe state, including on duplicates/out-of-order webhooks."""
    key = env["STRIPE_KEY"]
    plan = expiry = 0
    catalog = prices()
    if len(set(catalog)) != len(catalog):
        raise ValueError("duplicate price")
    subscriptions = stripe.Subscription.list(
        customer=customer, status="all", limit=100, api_key=key
    )
    for sub in subscriptions.auto_paging_iter():
        if sub["status"] not in ("active", "trialing") or getattr(
            sub, "pause_collection", None
        ):
            continue
        for item in sub["items"]["data"]:
            price = item["price"]["id"]
            until = item["current_period_end"]
            if (
                price in catalog
                and until > time.time()
                and catalog.index(price) + 1 > plan
            ):
                plan, expiry = catalog.index(price) + 1, until
    db.execute(
        "update users set plan=?,expiry=?,token=case when ?=4 then token end where customer=?",
        (plan, expiry, plan, customer),
    )
    return plan


def billing(email, tier):
    key = env["STRIPE_KEY"]
    origin = env["ORIGIN"] + "/"
    with connect() as db:
        db.execute("begin immediate")
        customer = db.execute(
            "select customer from users where email=?", (email,)
        ).fetchone()[0]
        if not customer:
            customer = stripe.Customer.create(
                email=email, api_key=key, idempotency_key=digest(email)
            ).id
            db.execute("update users set customer=? where email=?", (customer, email))
    if tier == 0 or reconcile_customer(customer):
        return stripe.billing_portal.Session.create(
            customer=customer, return_url=origin, api_key=key
        ).url
    return stripe.checkout.Session.create(
        mode="subscription",
        customer=customer,
        line_items=[dict(price=prices()[tier - 1], quantity=1)],
        success_url=origin,
        cancel_url=origin,
        api_key=key,
        idempotency_key=f"{customer}-{tier}-{int(time.time()) // 1800}",
    ).url


def reconcile_customer(customer):
    with connect() as db:
        db.execute("begin immediate")
        return reconcile(db, customer)


def webhook(body, signature):
    event = stripe.Webhook.construct_event(
        body, signature, env["STRIPE_WEBHOOK_SECRET"]
    )
    if event.type.startswith(
        ("customer.subscription.", "invoice.", "checkout.session.")
    ):
        customer = getattr(event.data.object, "customer", None)
        with connect() as db:
            if (
                customer
                and db.execute(
                    "select 1 from users where customer=?", (customer,)
                ).fetchone()
            ):
                reconcile_customer(customer)


def dispatch():
    with connect() as db:
        report = latest(db)
        users = db.execute("select * from users").fetchall()
    if not report or report["issued"] != str(today()):
        raise ValueError("no current issue")
    hooks = json.loads(env.get("WEBHOOK_TARGETS", "{}"))
    failures = 0
    for user in users:
        tier = level(user, time.time())
        email = user["email"]
        changes = [r for r in report["changes"] if r["id"] in json.loads(user["book"])]
        for topic, events in (("risk", changes), ("anomaly", report["anomalies"])):
            if tier < 2 or not events or topic not in json.loads(user["topics"]):
                continue
            for channel in (
                ["mail", "hook"] if tier == 4 and email in hooks else ["mail"]
            ):
                identity = (report["issued"], email, topic, channel)
                with connect() as db:
                    db.execute("begin immediate")
                    if db.execute(
                        "select 1 from notifications where day=? and email=? and topic=? and channel=? and sent=1",
                        identity,
                    ).fetchone():
                        continue
                    try:
                        if channel == "mail":
                            # Never put private contracts or serials in mail.
                            message(
                                email,
                                topic.upper(),
                                count=len(events),
                                day=report["issued"],
                                url=env["ORIGIN"] + "/",
                            )
                        else:
                            target = hooks[email]
                            if (
                                not target["url"].startswith("https://")
                                or len(target["secret"]) < 32
                            ):
                                raise ValueError("invalid provisioned target")
                            body = json.dumps(
                                dict(day=report["issued"], topic=topic, events=events)
                            ).encode()
                            sig = hmac.new(
                                target["secret"].encode(), body, "sha256"
                            ).hexdigest()
                            httpx.post(
                                target["url"],
                                content=body,
                                headers={
                                    "Content-Type": "application/json",
                                    "X-Radar-Signature": sig,
                                    "Idempotency-Key": digest(str(identity)),
                                },
                                timeout=8,
                            ).raise_for_status()
                        db.execute(
                            "insert or replace into notifications values(?,?,?,?,1)",
                            identity,
                        )
                    except Exception:
                        failures += 1
    if failures:
        raise RuntimeError(f"{failures} notifications failed; retry dispatch")
