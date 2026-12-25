"""RetailersWish web server."""

import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Cookie, FastAPI, Request, Response
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles

from app import (
    accounts,
    approvals,
    assets,
    assistant,
    bank,
    bill_files,
    bill_links,
    breaches,
    cheques,
    clean_start,
    connections,
    contracts,
    counts,
    deliveries,
    dues,
    einvoice,
    employees,
    field,
    follow_up,
    forecast,
    gst_portal,
    gstr1,
    gstr2b,
    gstr9,
    help,
    insights,
    instalments,
    items,
    leave,
    licences,
    linked,
    loyalty,
    medical,
    members,
    money,
    notes,
    offers,
    online,
    orders,
    parties,
    pay,
    pay_returns,
    payroll,
    photos,
    price_asks,
    price_lists,
    privacy,
    punches,
    purchases,
    rebates,
    receipts,
    recipes,
    repacks,
    reports,
    restock,
    rounds,
    sale_orders,
    sales,
    salespeople,
    serials,
    shifts,
    sign_in,
    staff,
    statements,
    stock,
    stock_requests,
    subscriptions,
    tally,
    tds,
    transfers,
    trips,
    two_steps,
    unusual,
    vouchers,
    workshop,
)
from app.core import SignedIn
from app.db import open_pool, transaction
from app.faults import catcher
from app.security import token_hash
from app.subscriptions import standing


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.pool = open_pool()
    yield
    app.state.pool.close()


app = FastAPI(title="RetailersWish", lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=1000)
ROUTERS = [m.router for m in (
    sign_in, staff, items, parties, sales, notes, vouchers, orders, purchases, transfers, money,
    reports, offers, loyalty, stock, serials, counts,
    sale_orders, deliveries, salespeople, accounts, bank, tally, gstr1, gstr2b,
    online, linked, einvoice, employees, payroll, subscriptions, help,
    medical, price_lists, dues, field, trips, privacy, breaches,
    insights, repacks, members, instalments, workshop, rounds, follow_up, licences,
    connections, pay, bill_links, photos, pay_returns, assistant,
    recipes, receipts, stock_requests, shifts, assets, statements, bill_files, gstr9, two_steps, leave, contracts, rebates, cheques, tds, price_asks, clean_start, punches, gst_portal,
    approvals, unusual, forecast, restock,
)] + [approvals.router_for_asking()]
for router in ROUTERS:
    app.include_router(router)
app.add_exception_handler(approvals.Needed, approvals.tell)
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
        response.headers.setdefault("Cache-Control", "no-store")
    return response


# ---- Signing out. Signing in is in app/sign_in.py. ----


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
        "       b.code AS shop_code, b.id AS business_id, b.medical, b.distributor, b.visit_places, u.new_password_due, "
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
        # Bank accounts that the shop has besides the main one.
        "banks": caller.db.execute("SELECT id, name FROM accounts WHERE grp = 'bank' AND active ORDER BY name").fetchall(),
        "subscription": standing(caller), "notices": notices, "privacy": privacy.to_do(caller),
    }


@app.get("/api/health")
def health(request: Request):
    with transaction(request.app.state.pool) as db:
        db.execute("SELECT 1")
    return {"ok": True}


# The built screens, when they are there. Kept last so that it never hides a route.
SCREENS = Path(os.environ.get("SCREENS_DIR", Path(__file__).parents[2] / "frontend" / "dist"))
if SCREENS.is_dir():
    app.mount("/", StaticFiles(directory=SCREENS, html=True))
