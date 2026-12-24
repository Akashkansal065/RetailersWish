"""RetailersWish web server."""

import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Cookie, FastAPI, HTTPException, Request, Response
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import (
    accounts,
    bank,
    breaches,
    counts,
    deliveries,
    dues,
    einvoice,
    employees,
    field,
    gstr1,
    help,
    items,
    loyalty,
    medical,
    money,
    notes,
    offers,
    online,
    orders,
    parties,
    payroll,
    price_lists,
    privacy,
    purchases,
    reports,
    sale_orders,
    sales,
    salespeople,
    serials,
    staff,
    stock,
    subscriptions,
    tally,
    transfers,
    trips,
    vouchers,
)
from app.core import SignedIn
from app.db import act_as, open_pool, transaction
from app.faults import catcher, visitor
from app.fields import Password, ShopCode, Username
from app.security import new_token, password_matches, token_hash
from app.staff import end_sessions, set_password
from app.subscriptions import standing

SESSION_DAYS = 30
MAX_FAILURES = 10  # wrong passwords for one login within 15 minutes


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.pool = open_pool()
    yield
    app.state.pool.close()


app = FastAPI(title="RetailersWish", lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=1000)
ROUTERS = [m.router for m in (
    staff, items, parties, sales, notes, vouchers, orders, purchases, transfers, money,
    reports, offers, loyalty, stock, serials, counts,
    sale_orders, deliveries, salespeople, accounts, bank, tally, gstr1,
    online, einvoice, employees, payroll, subscriptions, help,
    medical, price_lists, dues, field, trips, privacy, breaches,
)]
for router in ROUTERS:
    app.include_router(router)
app.add_exception_handler(Exception, catcher("server"))


@app.middleware("http")
async def protect(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    if not request.url.path.startswith(("/docs", "/openapi")):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


# ---- Signing in and out ----


class Login(BaseModel):
    shop_code: ShopCode
    username: Username
    password: str


@app.post("/api/login", status_code=204)
def login(body: Login, request: Request, response: Response):
    who = (body.shop_code, body.username)
    pool = request.app.state.pool
    with transaction(pool) as db:
        db.execute("DELETE FROM login_failures WHERE at < now() - interval '15 minutes'")
        failures = db.execute(
            "SELECT count(*) AS n FROM login_failures WHERE code = %s AND username = %s", who
        ).fetchone()["n"]
        found = db.execute("SELECT * FROM find_login(%s, %s)", who).fetchone()
    if failures >= MAX_FAILURES:
        raise HTTPException(429, "Too many wrong passwords. Try again in 15 minutes.")

    matches = password_matches(found and found["password_hash"], body.password)
    ip, device = visitor(request)
    with transaction(pool) as db:
        if not matches:
            db.execute("INSERT INTO login_failures (code, username) VALUES (%s, %s)", who)
        if found:
            act_as(db, found["business_id"], found["user_id"])
            db.execute("DELETE FROM sign_ins WHERE at < now() - interval '1 year'")
            db.execute(
                "INSERT INTO sign_ins (business_id, user_id, ok, ip, device) VALUES (%s, %s, %s, %s, %s)",
                (found["business_id"], found["user_id"], matches and found["state"] == "active", ip, device),
            )
    if not matches:
        raise HTTPException(401, "The shop code, username or password is wrong")
    if found["state"] != "active":
        with transaction(pool) as db:
            raise HTTPException(403, why_closed(db, found["state"], found["reason"]))

    token = new_token()
    with transaction(pool) as db:
        act_as(db, found["business_id"], found["user_id"])
        db.execute("DELETE FROM login_failures WHERE code = %s AND username = %s", who)
        db.execute("DELETE FROM sessions WHERE expires_at < now()")
        db.execute(
            "INSERT INTO sessions (token_hash, business_id, user_id, ip, device, expires_at) "
            "VALUES (%s, %s, %s, %s, %s, now() + make_interval(days => %s))",
            (token_hash(token), found["business_id"], found["user_id"], ip, device, SESSION_DAYS),
        )
    response.set_cookie(
        "session", token, max_age=SESSION_DAYS * 86400, httponly=True, samesite="strict",
        secure=os.environ.get("INSECURE_COOKIES") != "1",
    )


def why_closed(db, state: str, reason: str) -> str:
    """Only for people who gave the right password."""
    text = {
        "waiting": "Your shop is waiting for approval.",
        "blocked": "Your shop is blocked.",
        "closed": "Your shop's account is closed.",
        "person": "Your login is blocked.",
    }[state]
    support = db.execute("SELECT support_phone, support_email FROM service_settings").fetchone()
    contact = " or ".join(filter(None, support.values()))
    return " ".join(filter(None, [
        text, reason and f"Reason: {reason.rstrip('.')}.", contact and f"Contact support: {contact}"]))


@app.post("/api/logout", status_code=204)
def logout(caller: SignedIn, response: Response, session: Annotated[str, Cookie()]):
    caller.db.execute("DELETE FROM sessions WHERE token_hash = %s", (token_hash(session),))
    response.delete_cookie("session")


# ---- The signed-in user ----


@app.get("/api/me")
def me(caller: SignedIn):
    """The permissions tell the screens which features and tabs to show."""
    user = caller.db.execute(
        "SELECT u.id, u.username, u.name, r.name AS role, b.name AS business, "
        "       b.code AS shop_code, b.id AS business_id, b.medical, b.distributor, u.new_password_due, "
        "       EXISTS (SELECT FROM employees e WHERE e.user_id = u.id) AS on_payroll "
        "FROM users u JOIN businesses b ON b.id = u.business_id JOIN roles r ON r.id = u.role_id "
        "WHERE u.id = %s",
        (caller.user_id,),
    ).fetchone()
    stores = caller.db.execute("SELECT id, name FROM stores ORDER BY created_at").fetchall()
    notices = caller.db.execute(
        "SELECT id, text FROM announcements WHERE now() BETWEEN starts_at AND ends_at ORDER BY starts_at"
    ).fetchall()
    return {
        **user, "permissions": sorted(caller.permissions), "store_id": caller.home, "stores": stores,
        # What this person may put into a role, which does not shrink with the plan.
        "may_give": sorted(caller.role_permissions),
        "subscription": standing(caller), "notices": notices, "privacy": privacy.to_do(caller),
    }


class OwnPassword(BaseModel):
    current: str
    new: Password


@app.post("/api/me/password", status_code=204)
def change_own_password(body: OwnPassword, caller: SignedIn, session: Annotated[str, Cookie()]):
    stored = caller.db.execute(
        "SELECT password_hash FROM users WHERE id = %s", (caller.user_id,)
    ).fetchone()["password_hash"]
    if not password_matches(stored, body.current):
        raise HTTPException(400, "Your current password is wrong")
    set_password(caller, caller.user_id, body.new)
    end_sessions(caller, caller.user_id, keep=session)


@app.get("/api/health")
def health(request: Request):
    with transaction(request.app.state.pool) as db:
        db.execute("SELECT 1")
    return {"ok": True}


# The built screens, when they are there. Kept last so that it never hides a route.
SCREENS = Path(os.environ.get("SCREENS_DIR", Path(__file__).parents[2] / "frontend" / "dist"))
if SCREENS.is_dir():
    app.mount("/", StaticFiles(directory=SCREENS, html=True))
