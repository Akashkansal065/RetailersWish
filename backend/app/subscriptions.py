"""The shop's own side of its subscription: signing up, choosing a plan, paying."""

import json
import os
from datetime import date, timedelta
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, StringConstraints, model_validator

from app import billing, messages, privacy, razorpay
from app.admin import create_business
from app.core import Caller, lock, needs, today
from app.db import act_as, transaction
from app.faults import visitor
from app.fields import Addons, Email, Name, Password, ShopCode, Username, indian_mobile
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
    agreed: bool = False  # to the terms and the privacy notice, by someone who is 18 or older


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
    if not body.agreed:
        raise HTTPException(422, "Please confirm that you are 18 or older and accept the terms and the privacy notice")
    ip, _ = visitor(request)
    with transaction(request.app.state.pool) as db:
        settings = billing.service(db)
        if settings["sign_up"] == "closed":
            raise HTTPException(403, "New shops cannot sign up here. Please contact us.")
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended('sign-up', 0))")
        db.execute("DELETE FROM sign_ups WHERE at < now() - interval '1 year'")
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
        db.execute("SELECT set_config('app.business_id', %s, true)", (str(business),))
        privacy.agree(db, business, body.name, ip)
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


def labels(tabs: list[str]) -> list[str]:
    return [
        details["label"] for feature, entry in CATALOGUE.items()
        for tab, details in entry["tabs"].items() if f"{feature}.{tab}" in tabs
    ]


def pays_by_year(caller: Caller) -> bool:
    last = caller.db.execute(
        "SELECT months FROM plan_payments WHERE state = 'paid' AND months IS NOT NULL ORDER BY paid_at DESC LIMIT 1"
    ).fetchone()
    return bool(last and last["months"] >= 12)


def addon_list(caller: Caller, held: dict[UUID, dict], ends_on: date | None) -> list[dict]:
    """The add-ons that the shop has or can buy. "now" is the price of one until the last day."""
    by_year = pays_by_year(caller)
    return [
        {key: addon[key] for key in ("id", "name", "about", "price_month", "price_year", "users", "stores", "on_sale")}
        | {"tabs": labels(addon["tabs"]), "paid": mine["paid"], "given": mine["given"],
           "now": billing.price_until(addon, ends_on, by_year) if billing.days_left(ends_on) else None}
        for addon in caller.db.execute("SELECT * FROM addons ORDER BY position, name").fetchall()
        if (mine := held.get(addon["id"], {"paid": 0, "given": 0}))["paid"] or mine["given"]
        or addon["on_sale"] and (addon["price_month"] or addon["price_year"])
    ]


@router.get("/api/subscription")
def subscription(caller: See):
    db = caller.db
    now = standing(caller)
    rights = db.execute(
        "SELECT s.plan_id, r.* FROM subscription_rights r JOIN subscriptions s ON s.business_id = r.business_id"
    ).fetchone()
    addons = db.execute("SELECT * FROM addons").fetchall()
    return {
        **now, "plan_id": rights["plan_id"], "usage": usage(caller),
        "max_users": rights["max_users"], "max_stores": rights["max_stores"],
        "missing": labels(rights["left_out"]),
        "addons": addon_list(caller, billing.held_addons(db, caller.business_id), now["ends_on"]),
        # Which add-ons give something on the shop's own plan
        "fits": [one["id"] for one in addons if billing.adds_to(billing.find_plan(db, rights["plan_id"]), one)],
        "can_pay_online": bool(db.execute(
            "SELECT count(*) = 2 AS ready FROM service_keys "
            "WHERE name IN ('razorpay.key_id', 'razorpay.key_secret')").fetchone()["ready"]),
        "plans": [
            {key: plan[key] for key in (
                "id", "name", "about", "price_month", "price_year", "max_users", "max_stores")}
            | {"missing": labels(plan["left_out"]), "fits": [one["id"] for one in addons if billing.adds_to(plan, one)]}
            for plan in db.execute(
                "SELECT * FROM plans WHERE on_sale AND (price_month IS NOT NULL OR price_year IS NOT NULL) "
                "ORDER BY position, price_month, name").fetchall()
        ],
        "payments": db.execute(
            "SELECT p.id, p.at, p.paid_at, p.months, p.addons, p.amount, p.method, p.state, p.number, p.invoice, "
            "  p.ends_on, p.link, n.name AS plan FROM plan_payments p JOIN plans n ON n.id = p.plan_id "
            "ORDER BY p.at DESC LIMIT 100").fetchall(),
    }


class Choice(BaseModel):
    """A plan for some months with add-ons, or without months only more add-ons until the last day."""

    plan_id: UUID | None = None
    months: Literal[1, 12] | None = None
    addons: Addons = {}

    @model_validator(mode="after")
    def one_or_the_other(self):
        if (self.plan_id is None) != (self.months is None) or not (self.months or self.addons):
            raise ValueError("choose a plan with months, or add-ons")
        return self


def quote(caller: Caller, choice: Choice) -> dict:
    now = caller.db.execute("SELECT * FROM subscriptions").fetchone()
    if not now["ends_on"]:
        raise HTTPException(409, "Your subscription never ends, so there is nothing to pay here. "
                                 "Ask us under Help if you need an add-on.")
    held = billing.held_addons(caller.db, caller.business_id)
    plan = billing.find_plan(caller.db, choice.plan_id or now["plan_id"])
    if not plan or choice.months and not (plan["on_sale"] and billing.price(plan, choice.months)):
        raise HTTPException(404, "This plan is not on sale")
    chosen = choose_addons(caller, plan, choice, held)
    if not choice.months:
        return quote_more(caller, now, chosen)
    amount = billing.price(plan, choice.months)
    for addon, quantity in chosen:
        each = billing.addon_price(addon, choice.months)
        if not each:
            raise HTTPException(409, f"{addon['name']} is only sold by the year")
        amount += each * quantity
    has = chosen + [(one, one["given"]) for one in held.values()]
    used = usage(caller)
    for what, label in (("users", "people who can sign in"), ("stores", "stores")):
        most = plan[f"max_{what}"]
        if most is None:
            continue
        most += sum(addon[what] * quantity for addon, quantity in has)
        if used[what] > most:
            raise HTTPException(409, f"With this choice there is room for {most} {label}, and you have {used[what]}. "
                                     "Add more room, or choose a larger plan.")
    old = billing.worth(billing.find_plan(caller.db, now["plan_id"]), billing.paid_for(held))
    return {"amount": amount, "plan": plan, "addons": chosen, "covers_until": None, "ends_on": billing.new_end(
        now["ends_on"], now["trial"], old, billing.worth(plan, chosen), choice.months)}


def choose_addons(caller: Caller, plan: dict, choice: Choice, held: dict[UUID, dict]) -> list[tuple[dict, int]]:
    rows = caller.db.execute("SELECT * FROM addons WHERE id = ANY(%s) ORDER BY position, name",
                             (list(choice.addons),)).fetchall()
    if len(rows) < len(choice.addons):
        raise HTTPException(404, "This add-on is not on sale")
    for addon in rows:
        quantity, mine = choice.addons[addon["id"]], held.get(addon["id"], {"paid": 0, "given": 0})
        # What a shop has already it can renew, even after it was taken off sale.
        may_renew = choice.months and quantity <= mine["paid"]
        if not (addon["on_sale"] or may_renew) or not (addon["price_month"] or addon["price_year"]):
            raise HTTPException(404, f"{addon['name']} is not on sale")
        if not billing.adds_to(plan, addon):
            raise HTTPException(409, f"The {plan['name']} plan already includes this: {addon['name']}")
        countable = addon["users"] or addon["stores"]
        already = mine["given"] + (0 if choice.months else mine["paid"])
        if not countable and quantity + already > 1:
            raise HTTPException(409, f"You need this only once: {addon['name']}")
    return [(addon, choice.addons[addon["id"]]) for addon in rows]


def quote_more(caller: Caller, now: dict, chosen: list[tuple[dict, int]]) -> dict:
    if now["trial"]:
        raise HTTPException(409, "During the free trial, choose add-ons together with a plan")
    if not billing.days_left(now["ends_on"]):
        raise HTTPException(409, "Your subscription has ended. Renew it, and choose add-ons with it.")
    by_year = pays_by_year(caller)
    return {
        "amount": sum(billing.price_until(addon, now["ends_on"], by_year) * quantity for addon, quantity in chosen),
        "plan": billing.find_plan(caller.db, now["plan_id"]), "addons": chosen,
        "ends_on": now["ends_on"], "covers_until": now["ends_on"],
    }


@router.post("/api/subscription/quote")
def show_quote(body: Choice, caller: Edit):
    offer = quote(caller, body)
    return {"amount": offer["amount"], "ends_on": offer["ends_on"]}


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
        "id": uuid4(), "business_id": caller.business_id, "plan_id": offer["plan"]["id"],
        "months": body.months, "covers_until": offer["covers_until"], "amount": offer["amount"],
        "method": "razorpay", "reference": "",
    }
    billing.add_payment(caller.db, payment, offer["addons"])
    home = os.environ.get("PUBLIC_URL") or str(request.base_url)
    what = f"{offer['plan']['name']}, {'1 month' if body.months == 1 else '1 year'}" if body.months else "add-ons"
    link = razorpay.make_link(
        caller.db, payment, f"RetailersWish {what}", f"{home.rstrip('/')}/?paid=1")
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
