"""Private same-origin dashboard. Machine credentials cannot manage billing or data."""

import csv
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

import stripe
from fastapi import FastAPI, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import providers as api
from .engine import latest, parse_book, portfolio
from .store import connect, init, level, today, visible_book
from .tools import QUERIES, account, mcp, origin

HERE = Path(__file__).parent
templates = Jinja2Templates(directory=HERE)
cookie = "__Host-radar"
machine = mcp.streamable_http_app()


@asynccontextmanager
async def lifespan(app):
    if len(os.environ.get("LOGIN_SECRET", "")) < 32:
        raise RuntimeError("Set a high entropy LOGIN_SECRET of at least 32 characters")
    init()
    async with mcp.session_manager.run():
        yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


def redirect():
    return RedirectResponse("/", 303)


def user_for(req, machine=False):
    if machine:
        auth = req.headers.get("authorization", "")
        if not auth.startswith("Bearer "):
            return None
        sql = "select * from users where token=?"
        params = (api.digest(auth[7:]),)
    else:
        sql = "select users.* from sessions join users using(email) where sessions.digest=? and sessions.until>?"
        params = (api.digest(req.cookies.get(cookie, "")), time.time())
    with connect() as db:
        return db.execute(sql, params).fetchone()


def require(req, minimum=0):
    user = user_for(req)
    if not user or level(user, time.time()) < minimum:
        raise HTTPException(403, "Sign in or upgrade to continue")
    return user


def limit(key, n):
    now = int(time.time())
    with connect() as db:
        db.execute("delete from limits where until<=?", (now,))
        count = db.execute(
            "insert into limits values(?,1,?) on conflict(bucket) do update set n=n+1 returning n",
            (api.digest(key), now + 600),
        ).fetchone()[0]
    if count > n:
        raise HTTPException(429, "Try again later")


@app.middleware("http")
async def boundary(req, call_next):
    path = req.url.path
    machine_request = path.startswith(("/mcp", "/api/"))
    if req.headers.get("origin", origin) != origin:
        return JSONResponse({}, 403)
    token = None
    if machine_request:
        user = user_for(req, True)
        if level(user, time.time()) != 4:
            return JSONResponse({}, 401, headers={"WWW-Authenticate": "Bearer"})
        token = account.set(user)
    elif (
        req.method == "POST"
        and path != "/stripe"
        and req.headers.get("origin") != origin
    ):
        return JSONResponse({}, 403)
    try:
        response = await call_next(req)
        response.headers.update(
            {
                "Cache-Control": "private, no-store",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self' https://formspree.io https://checkout.stripe.com https://billing.stripe.com",
            }
        )
        return response
    finally:
        if token is not None:
            account.reset(token)


app.add_middleware(TrustedHostMiddleware, allowed_hosts=[urlsplit(origin).hostname])


def otp(email, code):
    return hmac.new(
        os.environ["LOGIN_SECRET"].encode(),
        (email + "|" + code).encode(),
        hashlib.sha256,
    ).hexdigest()


@app.post("/login")
def login(
    req: Request,
    email: str = Form(max_length=254),
    code: str = Form(default="", max_length=8),
):
    email = email.strip().lower()
    if not re.fullmatch(r"[a-z0-9._+%-]+@[a-z0-9.-]+\.[a-z]{2,}", email):
        raise HTTPException(400, "Invalid email")
    limit(req.client.host, 30)
    limit(email, 10 if code else 3)
    now = int(time.time())
    if not code:
        code = f"{secrets.randbelow(10**8):08d}"
        with connect() as db:
            db.execute("delete from challenges where until<=?", (now,))
            db.execute(
                "insert or replace into challenges values(?,?,?,5)",
                (email, otp(email, code), now + 600),
            )
        api.message(email, "LOGIN", code=code)
        return templates.TemplateResponse(req, "login.html", {"email": email})
    with connect() as db:
        challenge = db.execute(
            "update challenges set tries=tries-1 where email=? and until>? and tries>0 returning digest",
            (email, now),
        ).fetchone()
        valid = challenge and secrets.compare_digest(challenge[0], otp(email, code))
        if valid:
            db.execute("delete from challenges where email=?", (email,))
            db.execute("insert or ignore into users(email) values(?)", (email,))
            db.execute("delete from sessions where until<=?", (now,))
            session = secrets.token_urlsafe(32)
            db.execute(
                "insert into sessions values(?,?,?)",
                (api.digest(session), email, now + 43200),
            )
    if not valid:
        raise HTTPException(403, "Invalid or expired code")
    res = redirect()
    res.set_cookie(
        cookie, session, secure=True, httponly=True, samesite="lax", max_age=43200
    )
    return res


@app.post("/logout")
def logout(req: Request):
    with connect() as db:
        db.execute(
            "delete from sessions where digest=?",
            (api.digest(req.cookies.get(cookie, "")),),
        )
    res = redirect()
    res.delete_cookie(cookie, secure=True, httponly=True)
    return res


@app.post("/billing")
def billing(req: Request, tier: int = Form(ge=0, le=4)):
    user = require(req)
    if tier and os.environ.get("BILLING_ENABLED") != "1":
        raise HTTPException(503, "Checkout not enabled")
    limit("billing" + user["email"], 10)
    return RedirectResponse(api.billing(user["email"], tier), 303)


@app.post("/stripe")
async def stripe_events(req: Request):
    try:
        await run_in_threadpool(
            api.webhook, await req.body(), req.headers.get("stripe-signature", "")
        )
    except (ValueError, stripe.SignatureVerificationError):
        raise HTTPException(400, "Invalid webhook")
    return {"received": True}


@app.post("/topics")
def topics(req: Request, topics: list[str] = Form(default=[])):
    user = require(req)
    allowed = set(api.TOPICS) if level(user, time.time()) >= 2 else {"briefing"}
    if not set(topics) <= allowed:
        raise HTTPException(403)
    email = user["email"]
    with connect() as db:
        db.execute(
            "update users set topics=? where email=?", (json.dumps(topics), email)
        )
        db.execute(
            "insert into consent values(?,?,?)",
            (email, int(time.time()), json.dumps(topics)),
        )
    api.preferences(email, topics)
    return redirect()


@app.post("/book")
def book(
    req: Request,
    contents: str = Form(default="", max_length=100000),
    clear: bool = Form(default=False),
    upload: UploadFile | None = None,
):
    user = require(req, 2)
    try:
        if upload:
            raw = upload.file.read(100001)
            if len(raw) > 100000 or contents:
                raise ValueError("use one CSV input under 100 kB")
            contents = raw.decode("utf-8-sig")
        data = {} if clear else parse_book(contents, level(user, time.time()) < 3)
    except (TypeError, ValueError, csv.Error):
        raise HTTPException(
            400, "Invalid CSV. Use the displayed format, unique IDs and ISO dates."
        )
    with connect() as db:
        db.execute(
            "update users set book=? where email=?", (json.dumps(data), user["email"])
        )
    return redirect()


@app.post("/token")
def token(req: Request, revoke: bool = Form(default=False)):
    user = require(req, 4)
    key = None if revoke else secrets.token_urlsafe(36)
    with connect() as db:
        db.execute(
            "update users set token=? where email=?",
            (api.digest(key) if key else None, user["email"]),
        )
    return {"bearer": key, "message": "Previous token revoked. Save the new value now."}


@app.get("/api/v1/{tool}")
def query(
    tool: str,
    aircraft_id: str = "",
    airport: str = "",
    offset: int = 0,
    extra_days: int = 0,
    since: str = "1970-01-01",
):
    import inspect

    if tool not in QUERIES:
        raise HTTPException(404)
    fn = QUERIES[tool]
    params = locals()
    try:
        return fn(**{k: params[k] for k in inspect.signature(fn).parameters})
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.get("/radar.css")
def styles():
    return FileResponse(HERE / "radar.css")


@app.get("/scorecard")
def accuracy():
    with connect() as db:
        report = latest(db)
    return {"issued": report.get("issued"), "accuracy": report.get("accuracy", [])}


@app.get("/ready")
def ready():
    with connect() as db:
        report = latest(db)
    needed = [
        "BREVO_KEY",
        "BREVO_LOGIN",
        "BREVO_ANOMALY",
        "BREVO_RISK",
        "STRIPE_KEY",
        "STRIPE_WEBHOOK_SECRET",
        "FORMSPREE_ID",
        "LOGIN_SECRET",
        "REVISION",
        *["BREVO_LIST_" + k.upper() for k in api.TOPICS],
    ]
    valid = (
        all(os.environ.get(k) for k in needed)
        and len(os.environ["LOGIN_SECRET"]) >= 32
        and report.get("issued") == str(today())
    )
    catalog = [os.environ.get("STRIPE_PRICE_" + name.upper()) for name in api.PLANS[1:]]
    supported = sum(
        "30" in r["probabilities"] for r in report.get("aircraft", {}).values()
    )
    if not valid or not all(catalog) or len(set(catalog)) != 4 or not supported:
        raise HTTPException(503, "Not provisioned")
    return {
        "revision": os.environ["REVISION"],
        "issued": report["issued"],
        "supported_30d": supported,
    }


@app.get("/")
def home(req: Request, aircraft: str = "", slip: int = Query(default=0, ge=0, le=180)):
    user = user_for(req)
    tier = level(user, time.time())
    with connect() as db:
        report = latest(db)
    fresh = report.get("issued") == str(today())
    detail = report.get("aircraft", {}).get(aircraft) if tier >= 2 else None
    return templates.TemplateResponse(
        req,
        "home.html",
        dict(
            user=user,
            tier=tier,
            plans=api.PLANS,
            billing_enabled=os.environ.get("BILLING_ENABLED") == "1",
            topics=api.TOPICS,
            selected=json.loads(user["topics"]) if user else [],
            form_id=os.getenv("FORMSPREE_ID"),
            accuracy=report.get("accuracy", []),
            issued=report.get("issued"),
            fresh=fresh,
            pace=report.get("pace", []) if tier else [],
            report=report if tier >= 2 else {},
            detail=detail,
            slip=slip,
            book=portfolio(report, visible_book(user, tier), slip)
            if tier >= 2 and fresh
            else None,
        ),
    )


app.mount("/mcp", machine)
