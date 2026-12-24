"""The shop's own side of its subscription: signing up, choosing a plan, paying."""

import json
import os
from datetime import timedelta
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, StringConstraints

from app import billing, messages, razorpay
from app.admin import create_business
from app.core import Caller, lock, needs, today
from app.db import act_as, transaction
from app.faults import visitor
from app.fields import Email, Name, Password, ShopCode, Username, indian_mobile
from app.permissions import CATALOGUE
from app.sign_in import Held, held_proof, keep_address, use_up

router = APIRouter()

See = Annotated[Caller, needs("subscription.plan.view")]
Edit = Annotated[Caller, needs("subscription.plan.edit")]
PER_ADDRESS, PER_HOUR = 5, 60  # new shops in an hour


# ---- Signing up ----


class SignUp(BaseModel):
    shop: Name
    code: ShopCode
    name: Name
    phone: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9+ -]{10,20}$")]
    email: Email = ""
    username: Username
    password: Password


@router.get("/api/sign-up")
def sign_up_terms(request: Request):
    """What the sign-in page needs to know before anyone has signed in."""
    with transaction(request.app.state.pool) as db:
        terms = db.execute(
            "SELECT s.sign_up, s.trial_days, s.support_phone, s.support_email, p.name AS plan "
            "FROM service_settings s JOIN plans p ON p.id = s.trial_plan_id"
        ).fetchone()
        return {**terms, "ways": messages.ways(db)}


def belongs(proof: dict, body: SignUp) -> bool:
    """Whether the proof is about an address on the form."""
    if proof["for_user"]:
        return False
    if proof["kind"] == "phone":
        try:
            return indian_mobile(body.phone) == proof["address"]
        except ValueError:
            return False
    return body.email == proof["address"]


@router.post("/api/sign-up", status_code=201)
def sign_up(body: SignUp, request: Request, proof: Held = None):
    ip, _ = visitor(request)
    with transaction(request.app.state.pool) as db:
        settings = billing.service(db)
        if settings["sign_up"] == "closed":
            raise HTTPException(403, "New shops cannot sign up here. Please contact us.")
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended('sign-up', 0))")
        db.execute("DELETE FROM sign_ups WHERE at < now() - interval '1 day'")
        lately = db.execute(
            "SELECT count(*) AS everyone, count(*) FILTER (WHERE ip = %s) AS here "
            "FROM sign_ups WHERE at > now() - interval '1 hour'", (ip,),
        ).fetchone()
        if lately["here"] >= PER_ADDRESS or lately["everyone"] >= PER_HOUR:
            raise HTTPException(429, "Too many new shops just now. Try again in an hour.")
        shown, ready = held_proof(db, proof), messages.ways(db)
        if shown and not belongs(shown, body):
            shown = None
        if not shown and (ready["phone"] or ready["email"]):
            raise HTTPException(428, "Confirm your phone number or email address with a code first")
        try:
            business = create_business(
                db, body.code, body.shop, body.name, body.username, body.password)
        except UniqueViolation:
            raise HTTPException(409, "This shop code is taken. Choose another one.") from None
        db.execute("SELECT start_trial(%s, %s, %s)", (business, body.phone, body.email))
        db.execute("INSERT INTO sign_ups (ip) VALUES (%s)", (ip,))
        if shown:
            owner = db.execute(
                "SELECT user_id FROM find_login(%s, %s)", (body.code, body.username)).fetchone()["user_id"]
            act_as(db, business, owner)
            keep_address(db, owner, shown)
            if shown["kind"] == "google" and shown["trusted"]:
                keep_address(db, owner, {**shown, "kind": "email"})
            use_up(db, shown)
    return {"waiting": settings["sign_up"] == "approval"}


# ---- The plan ----


def standing(caller: Caller) -> dict:
    """What every screen shows about the subscription."""
    row = caller.db.execute(
        "SELECT p.name AS plan, s.trial, s.ends_on, x.grace_days, x.support_phone, x.support_email "
        "FROM subscriptions s JOIN plans p ON p.id = s.plan_id CROSS JOIN service_settings x"
    ).fetchone()
    end, grace = row["ends_on"], timedelta(days=row.pop("grace_days"))
    state = "free" if not end else "ended" if caller.closed_from else "grace" if end < today() else "active"
    return {**row, "state": state, "last_grace_day": end and end + grace,
            "days_left": end and (end - today()).days + 1}


def usage(caller: Caller) -> dict:
    return caller.db.execute(
        "SELECT (SELECT count(*) FROM users WHERE active) AS users, "
        "       (SELECT count(*) FROM stores) AS stores"
    ).fetchone()


def missing_from(plan: dict) -> list[str]:
    return [
        details["label"] for feature, entry in CATALOGUE.items()
        for tab, details in entry["tabs"].items() if f"{feature}.{tab}" in plan["left_out"]
    ]


@router.get("/api/subscription")
def subscription(caller: See):
    db = caller.db
    held = db.execute(
        "SELECT p.* FROM subscriptions s JOIN plans p ON p.id = s.plan_id").fetchone()
    return {
        **standing(caller), "plan_id": held["id"], "usage": usage(caller),
        "max_users": held["max_users"], "max_stores": held["max_stores"],
        "missing": missing_from(held),
        "can_pay_online": bool(db.execute(
            "SELECT count(*) = 2 AS ready FROM service_keys "
            "WHERE name IN ('razorpay.key_id', 'razorpay.key_secret')").fetchone()["ready"]),
        "plans": [
            {key: plan[key] for key in (
                "id", "name", "about", "price_month", "price_year", "max_users", "max_stores")}
            | {"missing": missing_from(plan)}
            for plan in db.execute(
                "SELECT * FROM plans WHERE on_sale AND (price_month IS NOT NULL OR price_year IS NOT NULL) "
                "ORDER BY position, price_month, name").fetchall()
        ],
        "payments": db.execute(
            "SELECT p.id, p.at, p.paid_at, p.months, p.amount, p.method, p.state, p.number, p.invoice, "
            "  p.ends_on, p.link, n.name AS plan FROM plan_payments p JOIN plans n ON n.id = p.plan_id "
            "ORDER BY p.at DESC LIMIT 100").fetchall(),
    }


class Choice(BaseModel):
    plan_id: UUID
    months: Literal[1, 12]


def quote(caller: Caller, choice: Choice) -> dict:
    plan = billing.find_plan(caller.db, choice.plan_id)
    amount = plan and plan["on_sale"] and billing.price(plan, choice.months)
    if not amount:
        raise HTTPException(404, "This plan is not on sale")
    now = caller.db.execute("SELECT * FROM subscriptions").fetchone()
    if not now["ends_on"]:
        raise HTTPException(409, "Your subscription never ends, so there is nothing to pay")
    used = usage(caller)
    for what, label in (("users", "people who can sign in"), ("stores", "stores")):
        most = plan[f"max_{what}"]
        if most is not None and used[what] > most:
            raise HTTPException(
                409, f"The {plan['name']} plan has room for {most} {label}, and you have {used[what]}.")
    old = billing.find_plan(caller.db, now["plan_id"])
    return {"amount": amount, "plan": plan["name"], "ends_on": billing.new_end(
        now["ends_on"], now["trial"], old, plan, choice.months)}


@router.post("/api/subscription/quote")
def show_quote(body: Choice, caller: Edit):
    return quote(caller, body)


@router.post("/api/subscription/pay", status_code=201)
def pay(body: Choice, caller: Edit, request: Request):
    """Start a payment, and say where to make it."""
    lock(caller, "subscription")
    offer = quote(caller, body)
    waiting = caller.db.execute(
        "SELECT count(*) AS n FROM plan_payments WHERE state = 'started' AND at > now() - interval '1 hour'"
    ).fetchone()["n"]
    if waiting >= 10:
        raise HTTPException(429, "You started many payments. Use one of them, or wait an hour.")
    payment = {
        "id": uuid4(), "business_id": caller.business_id, "plan_id": body.plan_id,
        "months": body.months, "amount": offer["amount"], "method": "razorpay", "reference": "",
    }
    billing.add_payment(caller.db, payment)
    home = os.environ.get("PUBLIC_URL") or str(request.base_url)
    period = "1 month" if body.months == 1 else "1 year"
    link = razorpay.make_link(
        caller.db, payment, f"RetailersWish {offer['plan']}, {period}", f"{home.rstrip('/')}/?paid=1")
    caller.db.execute(
        "UPDATE plan_payments SET link_id = %s, link = %s WHERE id = %s",
        (link["id"], link["short_url"], payment["id"]),
    )
    return {"link": link["short_url"]}


@router.post("/api/subscription/check")
def check_payments(caller: Edit):
    """After coming back from Razorpay. Asks them, and never believes the address bar."""
    lock(caller, "subscription")
    started = caller.db.execute(
        "SELECT * FROM plan_payments WHERE state = 'started' AND link_id IS NOT NULL "
        "AND at > now() - interval '7 days' ORDER BY at DESC LIMIT 5").fetchall()
    try:
        return {"paid": billing.check_links(caller.db, started)}
    except razorpay.RazorpayProblem as problem:
        raise HTTPException(424, f"Could not check the payment: {problem}. Try again in a minute.") from None


@router.post("/api/razorpay", status_code=204)
async def razorpay_calls(request: Request, x_razorpay_signature: Annotated[str, Header()] = ""):
    """Razorpay tells us about a payment here, even when the shop closed its browser."""
    body = await request.body()
    await run_in_threadpool(take_call, request.app.state.pool, body, x_razorpay_signature)


def take_call(pool, body: bytes, signature: str) -> None:
    with transaction(pool) as db:
        if not razorpay.signed_by_razorpay(db, body, signature):
            raise HTTPException(400, "Wrong signature")
        event = json.loads(body)
        if event.get("event") != "payment_link.paid":
            return
        link = event["payload"]["payment_link"]["entity"]
        business = db.execute("SELECT find_payment(%s) AS id", (link["id"],)).fetchone()["id"]
        if not business:
            return  # A link that was not made here, for example by hand on Razorpay's site.
        db.execute("SELECT set_config('app.business_id', %s, true)", (str(business),))
        payment = db.execute("SELECT * FROM plan_payments WHERE link_id = %s", (link["id"],)).fetchone()
        if link["status"] != "paid" or link["amount_paid"] < payment["amount"]:
            raise RuntimeError(f"Razorpay says that {link['id']} is paid, but not in full")
        billing.settle(db, payment["id"], event["payload"]["payment"]["entity"]["id"])
