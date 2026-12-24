"""What a subscription costs, until when it lasts, and what happens when it is paid.
The shops' web server and the panel both use this."""

import calendar
import json
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from psycopg import Connection

from app import razorpay
from app.core import financial_year, today
from app.taxes import inside

SAC = "997331"  # Licensing the right to use computer software


def add_months(day: date, months: int) -> date:
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))


def monthly(plan: dict) -> int | None:
    return plan["price_month"] or (plan["price_year"] and plan["price_year"] // 12)


def worth(plan: dict, addons: Iterable[tuple[dict, int]]) -> int | None:
    """What a month of a plan with some of each add-on costs, or None when the plan has no price."""
    base = monthly(plan)
    return base and base + sum((monthly(addon) or 0) * quantity for addon, quantity in addons)


def days_left(ends_on: date | None) -> int:
    """Today counts."""
    return max(0, (ends_on - today()).days + 1) if ends_on else 0


def new_end(ends_on: date | None, trial: bool, old: int | None, new: int | None, months: int) -> date:
    """Days that are left are kept. With another plan or other add-ons they are worth as many
    days as their price buys there, so a change neither costs nor gives anything. old and new
    are what a month is worth. Trial days were free, so they stay as they are."""
    left = days_left(ends_on)
    if old != new and not trial and old and new:
        left = left * old // new
    return add_months(today() + timedelta(days=left - 1), months)


def price(plan: dict, months: int) -> int | None:
    return {1: plan["price_month"], 12: plan["price_year"]}.get(months)


# ---- Add-ons ----


def addon_price(addon: dict, months: int) -> int | None:
    """One that is only sold by the month can still go with a year of a plan."""
    return price(addon, months) or (addon["price_month"] and addon["price_month"] * months)


def price_until(addon: dict, ends_on: date, by_year: bool) -> int | None:
    """One add-on from today to the last day, in whole rupees. A shop that pays its plan
    by the year also gets the price for a year here."""
    if by_year and addon["price_year"] or not addon["price_month"]:
        year = addon["price_year"]
    else:
        year = addon["price_month"] * 12
    return year and max(100, -(-year * days_left(ends_on) // 36500) * 100)


def adds_to(plan: dict, addon: dict) -> bool:
    """Whether an add-on gives anything that the plan does not have already."""
    return bool(
        set(addon["tabs"]) & set(plan["left_out"])
        or addon["users"] and plan["max_users"] is not None
        or addon["stores"] and plan["max_stores"] is not None
    )


def held_addons(db: Connection, business_id: UUID) -> dict[UUID, dict]:
    """The shop's add-ons, with how many of each it paid for and how many it was given."""
    return {row["id"]: row for row in db.execute(
        "SELECT a.*, h.paid, h.given FROM subscription_addons h JOIN addons a ON a.id = h.addon_id "
        "WHERE h.business_id = %s", (business_id,))}


def paid_for(held: dict[UUID, dict]) -> list[tuple[dict, int]]:
    return [(addon, addon["paid"]) for addon in held.values()]


def set_paid(db: Connection, business_id: UUID, wanted: dict[UUID, int]) -> None:
    """Make these the add-ons that the shop paid for. What it was given stays."""
    held = held_addons(db, business_id)
    for addon in held.keys() | wanted.keys():
        now, quantity = held.get(addon), wanted.get(addon, 0)
        where = {"business": business_id, "addon": addon, "paid": quantity}
        if not now:
            db.execute("INSERT INTO subscription_addons (business_id, addon_id, paid) "
                       "VALUES (%(business)s, %(addon)s, %(paid)s)", where)
        elif not quantity and not now["given"]:
            db.execute("DELETE FROM subscription_addons "
                       "WHERE business_id = %(business)s AND addon_id = %(addon)s", where)
        elif quantity != now["paid"]:
            db.execute("UPDATE subscription_addons SET paid = %(paid)s "
                       "WHERE business_id = %(business)s AND addon_id = %(addon)s", where)


def find_plan(db: Connection, plan_id: UUID) -> dict | None:
    return db.execute("SELECT * FROM plans WHERE id = %s", (plan_id,)).fetchone()


def service(db: Connection) -> dict:
    return db.execute("SELECT * FROM service_settings").fetchone()


def add_payment(db: Connection, payment: dict, addons: Iterable[tuple[dict, int]]) -> None:
    """Without months it is for add-ons only, and covers_until says until when."""
    chosen = [{"id": str(addon["id"]), "name": addon["name"], "quantity": quantity} for addon, quantity in addons]
    db.execute(
        "INSERT INTO plan_payments (id, business_id, plan_id, months, covers_until, addons, amount, method, reference) "
        "VALUES (%(id)s, %(business_id)s, %(plan_id)s, %(months)s, %(covers_until)s, %(addons)s, %(amount)s, "
        "  %(method)s, %(reference)s)", {**payment, "addons": json.dumps(chosen)},
    )


def settle(db: Connection, payment_id: UUID, reference: str) -> dict:
    """The money is here: extend the subscription and make the invoice. Settling a payment
    a second time changes nothing."""
    # The subscription first, so that two payments at once wait for each other.
    subscription = db.execute(
        "SELECT * FROM subscriptions WHERE business_id = "
        "  (SELECT business_id FROM plan_payments WHERE id = %s) FOR UPDATE", (payment_id,),
    ).fetchone()
    payment = db.execute(
        "SELECT * FROM plan_payments WHERE id = %s FOR UPDATE", (payment_id,)).fetchone()
    if payment["state"] == "paid":
        return payment
    shop = payment["business_id"]
    held = held_addons(db, shop)
    old = worth(find_plan(db, subscription["plan_id"]), paid_for(held))
    bought = {UUID(one["id"]): one["quantity"] for one in payment["addons"]}
    details = {row["id"]: row for row in db.execute(
        "SELECT * FROM addons WHERE id = ANY(%s)", (list(bought),))}
    extra = [(details[addon], quantity) for addon, quantity in bought.items()]
    new = find_plan(db, payment["plan_id"])
    ends_on = subscription["ends_on"]  # A subscription that never ends stays so.
    if payment["months"]:
        ends_on = ends_on and new_end(ends_on, subscription["trial"], old, worth(new, extra), payment["months"])
        db.execute("UPDATE subscriptions SET plan_id = %s, trial = false, ends_on = %s WHERE business_id = %s",
                   (new["id"], ends_on, shop))
        set_paid(db, shop, bought)
    else:
        ends_on = end_with_more(ends_on, payment["covers_until"], old, extra)
        if ends_on != subscription["ends_on"]:
            db.execute("UPDATE subscriptions SET ends_on = %s WHERE business_id = %s", (ends_on, shop))
        set_paid(db, shop, {addon: one["paid"] for addon, one in held.items()} | {
            addon: quantity + (held[addon]["paid"] if addon in held else 0) for addon, quantity in bought.items()})
    number, invoice = make_invoice(db, payment, new, ends_on)
    return db.execute(
        "UPDATE plan_payments SET state = 'paid', paid_at = now(), ends_on = %s, number = %s, "
        "  invoice = %s, reference = %s WHERE id = %s RETURNING *",
        (ends_on, number, json.dumps(invoice), reference, payment_id),
    ).fetchone()


def end_with_more(ends_on: date | None, covers_until: date, old: int | None, extra: list[tuple[dict, int]]) -> date | None:
    """The last day after buying more add-ons. Nearly always it stays the same. But the shop may
    have renewed after it opened the payment page, and then the price was for fewer days than the
    subscription has now. What was paid is spread over all of it, or a late payment of a few
    rupees would buy a whole year."""
    left, more = days_left(ends_on), sum((monthly(addon) or 0) * quantity for addon, quantity in extra)
    if ends_on == covers_until or not left or not old or not more:
        return ends_on
    left = (left * old + days_left(covers_until) * more) // (old + more)
    return today() + timedelta(days=left - 1)


def make_invoice(db: Connection, payment: dict, plan: dict, ends_on: date | None) -> tuple[str, dict]:
    settings = service(db)
    shop = db.execute(
        "SELECT b.name, b.gstin, b.state_code, "
        "  (SELECT address FROM stores s WHERE s.business_id = b.id ORDER BY created_at LIMIT 1) AS address "
        "FROM businesses b WHERE b.id = %s", (payment["business_id"],),
    ).fetchone()
    # Without a GSTIN no tax may be charged, and the paper is only a receipt.
    gstin = settings["seller_gstin"]
    away = bool(gstin and shop["state_code"] and shop["state_code"] != gstin[:2])
    tax = inside(payment["amount"], settings["gst_bp"] if gstin else 0, away)
    year = financial_year(datetime.now(UTC))
    last = db.execute(
        "INSERT INTO invoice_numbers (year, last) VALUES (%s, 1) "
        "ON CONFLICT (year) DO UPDATE SET last = invoice_numbers.last + 1 RETURNING last", (year,),
    ).fetchone()["last"]
    addons = ", ".join(
        one["name"] if one["quantity"] == 1 else f"{one['quantity']} × {one['name']}" for one in payment["addons"])
    if payment["months"]:
        period = "1 month" if payment["months"] == 1 else f"{payment['months']} months"
        text = f"RetailersWish, {plan['name']} plan, {period}{addons and f', with {addons}'}"
    else:
        text = f"RetailersWish, add-ons to the {plan['name']} plan: {addons}"
    return f"{settings['invoice_prefix']}/{year}/{last:05d}", {
        "seller": {"name": settings["seller_name"], "address": settings["seller_address"], "gstin": gstin},
        "buyer": shop, "sac": SAC, "gst_bp": settings["gst_bp"] if gstin else 0,
        "text": text,
        "until": ends_on and ends_on.isoformat(), **tax._asdict(),
    }


def check_links(db: Connection, payments: list[dict]) -> int:
    """Ask Razorpay about payments that were started. Says how many turned out to be paid."""
    held = razorpay.keys(db) if payments else None
    paid, problem = 0, None
    for payment in payments if held else []:
        try:
            link = razorpay.call(held, "GET", f"payment_links/{payment['link_id']}")
        except razorpay.RazorpayProblem as error:
            problem = error  # One link that Razorpay lost must not hold up the others.
            continue
        if link["status"] == "paid" and link["amount_paid"] >= payment["amount"]:
            settle(db, payment["id"], (link.get("payments") or [{}])[0].get("payment_id", ""))
            paid += 1
        elif link["status"] in ("expired", "cancelled"):
            db.execute("UPDATE plan_payments SET state = 'given up' WHERE id = %s", (payment["id"],))
    if problem and not paid:
        raise problem
    return paid
