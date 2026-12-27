import hashlib
import hmac
import json
import os
import sqlite3
import tempfile
import time
import unittest
from datetime import timedelta
from unittest.mock import patch

from fastapi.testclient import TestClient

origin = "https://test.example"
os.environ.update(
    ORIGIN=origin,
    LOGIN_SECRET="x" * 32,
    STRIPE_WEBHOOK_SECRET="whsec_demo",
    FORMSPREE_ID="fake",
)
from . import engine, providers
from .app import app
from .store import connect, today


def fixture(day):
    def ds(n):
        return str(day - timedelta(days=n))

    def record(uid, age, delay=None):
        row = dict(
            id=uid,
            msn=uid,
            airport="LFBO",
            maker="Airbus",
            programme="A350",
            coverage_start=ds(150),
            through=ds(1),
            vintage=ds(0),
            first=ds(age),
            hex="abc123",
        )
        if delay is not None:
            row["delivered"] = ds(age - delay)
        return row

    return dict(
        issued=ds(0),
        aircraft=[record(str(i), 100, 12) for i in range(12)]
        + [record("pending" + str(i), 100) for i in range(10)]
        + [record("privateABC", 3)],
    )


class Radar(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        os.environ["RADAR_DB"] = tmp.name + "/init.db"
        cls.client = cls.enterClassContext(
            TestClient(
                app, base_url=origin, headers={"Origin": origin}, follow_redirects=False
            )
        )

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        os.environ["RADAR_DB"] = tmp.name + "/state.db"
        self.client.cookies.clear()
        from .store import init

        init()
        with connect() as db:
            self.data = engine.freeze(db, fixture(today()), today())

    def login(self, tier=0, email="one@example.com"):
        with patch.object(providers, "message") as send:
            self.assertEqual(
                self.client.post("/login", data={"email": email}).status_code, 200
            )
            form = dict(email=email, code=send.call_args.kwargs["code"])
            result = self.client.post("/login", data=form)
            self.assertEqual(result.status_code, 303, result.text)
            self.assertIn("HttpOnly", result.headers["set-cookie"])
            self.assertEqual(self.client.post("/login", data=form).status_code, 403)
        with connect() as db:
            db.execute(
                "update users set plan=?,expiry=? where email=?",
                (tier, int(time.time()) + 600, email),
            )

    def test_tiers_and_privacy(self):
        self.assertIn("formspree.io/f/fake", self.client.get("/").text)
        self.assertNotIn("privateABC", self.client.get("/").text)
        self.assertEqual(
            self.client.post(
                "/login", headers={"Origin": "https://other.example"}
            ).status_code,
            403,
        )
        self.login(3)
        self.assertIn("privateABC", self.client.get("/?aircraft=privateABC").text)
        csv = "id,due,capital_usd,rent_usd_day\nprivateABC,2025-01-03,1234567,100"
        self.assertEqual(
            self.client.post("/book", data=dict(contents=csv)).status_code, 303
        )
        self.assertIn("1,234,567", self.client.get("/").text)
        self.assertEqual(
            self.client.post(
                "/book", data=dict(contents=csv.replace("100", "nan"))
            ).status_code,
            400,
        )
        self.client.post("/logout")
        self.login(3, "other@example.com")
        self.assertNotIn("1,234,567", self.client.get("/").text)
        with connect() as db:
            db.execute("update users set expiry=0")
        self.assertNotIn("privateABC", self.client.get("/").text)
        self.assertEqual(self.client.post("/book").status_code, 403)

    def test_issue(self):
        record = self.data["aircraft"]["privateABC"]
        self.assertEqual(record["probabilities"]["7"], 0)
        self.assertEqual(record["probabilities"]["14"], 0.5455)
        self.assertEqual(record["p50"], str(today() + timedelta(days=9)))
        with connect() as db:
            with self.assertRaises(ValueError):
                engine.freeze(db, fixture(today()), today())
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("delete from snapshots")
            after = fixture(today() + timedelta(days=17))
            after["aircraft"][-1].update(first=record["first"], delivered=record["p50"])
            settled = engine.freeze(db, after, today() + timedelta(days=17))
            self.assertEqual(settled["accuracy"][1]["brier"], 0.2066)
            self.assertEqual(settled["accuracy"][2]["n"], 0)
        doc = fixture(today())
        doc["aircraft"][-1]["hex"] = None
        self.assertFalse(engine.analyse(doc)["aircraft"]["privateABC"]["probabilities"])

    def test_anomaly(self):
        doc = fixture(today())
        day = lambda n: str(today() - timedelta(days=n))
        for r in doc["aircraft"][:12]:
            r.update(first=day(50), delivered=day(38))
        doc["aircraft"] = doc["aircraft"][:12] + doc["aircraft"][-1:]
        doc["aircraft"].extend(
            [dict(doc["aircraft"][-1], id=str(i), first=day(40)) for i in range(30, 33)]
        )
        self.assertEqual(len(engine.analyse(doc)["anomalies"][0]["affected"]), 3)

    def test_mcp(self):
        self.login(4)
        self.assertEqual(
            self.client.get("/api/v1/get_inventory_ageing").status_code, 401
        )
        self.assertEqual(self.client.post("/mcp/").status_code, 401)
        key = self.client.post("/token").json()["bearer"]
        headers = {
            "Authorization": "Bearer " + key,
            "Accept": "application/json, text/event-stream",
        }
        self.assertEqual(
            self.client.get("/api/v1/get_inventory_ageing", headers=headers).json()[
                "total"
            ],
            11,
        )
        result = self.client.post(
            "/mcp/",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "get_delivery_risk", "arguments": {}},
            },
        )
        self.assertIn("exposed_usd", result.text)
        self.client.post("/token", data={"revoke": "true"})
        self.assertEqual(self.client.post("/mcp/", headers=headers).status_code, 401)

    def test_webhook(self):
        self.login()
        with connect() as db:
            db.execute("update users set customer='cus_test'")
        self.assertEqual(self.client.post("/stripe", content=b"{}").status_code, 400)
        body = json.dumps(
            dict(
                id="evt_fake",
                object="event",
                type="customer.subscription.updated",
                data=dict(object=dict(object="subscription", customer="cus_test")),
            )
        )
        t = int(time.time())
        sig = hmac.new(
            b"whsec_demo", f"{t}.{body}".encode(), hashlib.sha256
        ).hexdigest()
        with (
            patch.object(providers, "prices", return_value=["a", "b", "c", "d"]),
            patch.dict(os.environ, STRIPE_KEY="sk_test"),
            patch("stripe.Subscription.list") as fetch,
        ):
            fetch.return_value.auto_paging_iter.return_value = [
                {
                    "status": "active",
                    "items": {
                        "data": [{"price": {"id": "b"}, "current_period_end": t + 300}]
                    },
                }
            ]
            headers = {"Stripe-Signature": f"t={t},v1={sig}"}
            self.assertEqual(
                self.client.post("/stripe", headers=headers, content=body).status_code,
                200,
            )
            self.assertIn("privateABC", self.client.get("/").text)
            fetch.return_value.auto_paging_iter.return_value = []
            self.client.post("/stripe", headers=headers, content=body)
            self.assertNotIn("privateABC", self.client.get("/").text)

    def test_alerts(self):
        self.login(2)
        with patch.object(providers, "preferences") as pref:
            self.client.post("/topics", data={"topics": "risk"})
            pref.assert_called_once_with("one@example.com", ["risk"])
        self.client.post(
            "/book",
            data={
                "contents": "id,due,capital_usd,rent_usd_day\nprivateABC,2027-01-01,0,0"
            },
        )
        with (
            patch.object(
                providers,
                "latest",
                return_value=dict(self.data, changes=[{"id": "privateABC"}]),
            ),
            patch.object(providers, "message") as msg,
        ):
            providers.dispatch()
            providers.dispatch()
            self.assertEqual(msg.call_count, 1)

    def test_upload_and_deadline(self):
        self.login(3)
        due = today() + timedelta(days=10)
        text = f"id,due,capital_usd,rent_usd_day\nprivateABC,{due},5000,10"
        result = self.client.post(
            "/book", files={"upload": ("book.csv", text, "text/csv")}
        )
        self.assertEqual(result.status_code, 303)
        self.assertIn("54.5% on time", self.client.get("/").text)
        self.assertIn("+4 days", self.client.get("/?slip=5").text)
        self.assertIn("5,000", self.client.get("/").text)

    def test_readiness_and_billing_default(self):
        self.login()
        self.assertEqual(
            self.client.post("/billing", data={"tier": 1}).status_code, 503
        )
        self.assertEqual(self.client.get("/ready").status_code, 503)
        cfg = {
            k: "1"
            for k in (
                "BREVO_LOGIN",
                "BREVO_KEY",
                "BREVO_RISK",
                "BREVO_ANOMALY",
                "STRIPE_KEY",
                "REVISION",
            )
        }
        cfg.update(
            {
                "BREVO_LIST_" + k.upper(): str(i)
                for i, k in enumerate(providers.TOPICS, 1)
            }
        )
        cfg.update(
            {"STRIPE_PRICE_" + k.upper(): "price_" + k for k in providers.PLANS[1:]}
        )
        with patch.dict(os.environ, cfg):
            self.assertEqual(self.client.get("/ready").json()["supported_30d"], 1)
            with patch("radar.app.latest", return_value=dict(self.data, aircraft={})):
                self.assertEqual(self.client.get("/ready").status_code, 503)
            with (
                patch.dict(os.environ, BILLING_ENABLED="1"),
                patch("stripe.Customer.create") as customer,
                patch("stripe.checkout.Session.create") as checkout,
                patch.object(providers, "reconcile_customer", return_value=0),
            ):
                customer.return_value.id = "cus_test"
                checkout.return_value.url = "https://checkout.stripe.com/example"
                res = self.client.post("/billing", data={"tier": 1})
                self.assertEqual(res.status_code, 303)
                self.assertEqual(
                    checkout.call_args.kwargs["line_items"][0]["price"], "price_Analyst"
                )
                self.assertEqual(self.client.post("/book").status_code, 403)
