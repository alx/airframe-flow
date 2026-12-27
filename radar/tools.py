"""One read-only query surface for the private app, REST and Streamable HTTP MCP."""

import os
from contextvars import ContextVar
from datetime import date
from urllib.parse import urlsplit

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from .engine import latest, portfolio
from .store import connect, today, visible_book

origin = os.environ["ORIGIN"]
if not origin.startswith("https://") or origin != "https://" + urlsplit(origin).netloc:
    raise ValueError("ORIGIN must be an HTTPS origin")
mcp = FastMCP(
    "Airframe Flow",
    stateless_http=True,
    json_response=True,
    streamable_http_path="/",
    transport_security=TransportSecuritySettings(
        allowed_hosts=[urlsplit(origin).netloc], allowed_origins=[origin]
    ),
)
account = ContextVar("account")


def snapshot():
    with connect() as db:
        data = latest(db)
    if data.get("issued") != str(today()):
        raise ValueError("Today's issue unavailable")
    return data


@mcp.tool()
def get_aircraft_status(aircraft_id: str) -> dict:
    """Use maker|programme|MSN from inventory. Includes report dates, sources and ADS-B match."""
    return snapshot()["aircraft"].get(aircraft_id, {"error": "unknown identity"})


@mcp.tool()
def predict_delivery(aircraft_id: str) -> dict:
    """Conditional reported-delivery probabilities and median date when supported."""
    return get_aircraft_status(aircraft_id)


@mcp.tool()
def get_prediction_evidence(aircraft_id: str) -> dict:
    """Frozen aircraft observations, peer support and revisions, latest 60 issues."""
    with connect() as db:
        import json

        return {
            "history": [
                dict(day=d, evidence=r)
                for d, b in db.execute(
                    "select day,body from snapshots order by day desc limit 60"
                )
                if (r := json.loads(b)["aircraft"].get(aircraft_id))
            ]
        }


@mcp.tool()
def get_delivery_risk(extra_days: int = 0) -> dict:
    """Simulate 0–180 extra days for this account's private portfolio."""
    if not 0 <= extra_days <= 180:
        raise ValueError("invalid scenario")
    return portfolio(snapshot(), visible_book(account.get(), 4), extra_days)


@mcp.tool()
def detect_production_anomalies() -> dict:
    """Aged cohorts with declining reported delivery pace. No causal inference."""
    return {"anomalies": snapshot()["anomalies"]}


@mcp.tool()
def get_inventory_ageing(airport: str = "", offset: int = 0) -> dict:
    """Reported first flights without reported delivery. ICAO filter, pages of 100."""
    rows = [
        r
        for r in snapshot()["aircraft"].values()
        if "age" in r and (not airport or r["airport"] == airport)
    ]
    return dict(total=len(rows), items=rows[max(0, offset) : max(0, offset) + 100])


@mcp.tool()
def compare_production_rates() -> dict:
    """Compare two adjacent 28-day periods within each covered site and programme."""
    return {"pace": snapshot()["pace"]}


@mcp.tool()
def get_forecast_revisions(since: str) -> dict:
    """Latest 30 issues on or after ISO date."""
    import json

    with connect() as db:
        return {
            day: json.loads(body)["changes"]
            for day, body in db.execute(
                "select day,body from snapshots where day>=? order by day desc limit 30",
                (str(date.fromisoformat(since)),),
            )
        }


QUERIES = {
    f.__name__: f
    for f in (
        get_aircraft_status,
        predict_delivery,
        get_prediction_evidence,
        get_delivery_risk,
        detect_production_anomalies,
        get_inventory_ageing,
        compare_production_rates,
        get_forecast_revisions,
    )
}
