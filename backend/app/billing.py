"""What a subscription costs, until when it lasts, and what happens when it is paid.
The shops' web server and the panel both use this."""

import calendar
import json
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


def new_end(ends_on: date | None, trial: bool, old: dict, new: dict, months: int) -> date:
    """Days that are left are kept. On another plan they are worth as many days as their
    price buys there, so changing plans neither costs nor gives anything. Trial days
    were free, so they stay as they are."""
    yesterday = today() - timedelta(days=1)
    left = max(0, (ends_on - yesterday).days) if ends_on else 0
    if old["id"] != new["id"] and not trial and monthly(old) and monthly(new):
        left = left * monthly(old) // monthly(new)
    return add_months(yesterday + timedelta(days=left), months)


def price(plan: dict, months: int) -> int | None:
    return {1: plan["price_month"], 12: plan["price_year"]}.get(months)


def find_plan(db: Connection, plan_id: UUID) -> dict | None:
    return db.execute("SELECT * FROM plans WHERE id = %s", (plan_id,)).fetchone()


def service(db: Connection) -> dict:
    return db.execute("SELECT * FROM service_settings").fetchone()


def add_payment(db: Connection, payment: dict) -> None:
    db.execute(
        "INSERT INTO plan_payments (id, business_id, plan_id, months, amount, method, reference) VALUES "
        "(%(id)s, %(business_id)s, %(plan_id)s, %(months)s, %(amount)s, %(method)s, %(reference)s)",
        payment,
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
    old, new = find_plan(db, subscription["plan_id"]), find_plan(db, payment["plan_id"])
    # A subscription that never ends stays so.
    ends_on = subscription["ends_on"] and new_end(
        subscription["ends_on"], subscription["trial"], old, new, payment["months"])
    db.execute(
        "UPDATE subscriptions SET plan_id = %s, trial = false, ends_on = %s WHERE business_id = %s",
        (new["id"], ends_on, payment["business_id"]),
    )
    number, invoice = make_invoice(db, payment, new, ends_on)
    return db.execute(
        "UPDATE plan_payments SET state = 'paid', paid_at = now(), ends_on = %s, number = %s, "
        "  invoice = %s, reference = %s WHERE id = %s RETURNING *",
        (ends_on, number, json.dumps(invoice), reference, payment_id),
    ).fetchone()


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
    period = "1 month" if payment["months"] == 1 else f"{payment['months']} months"
    return f"{settings['invoice_prefix']}/{year}/{last:05d}", {
        "seller": {"name": settings["seller_name"], "address": settings["seller_address"], "gstin": gstin},
        "buyer": shop, "sac": SAC, "gst_bp": settings["gst_bp"] if gstin else 0,
        "text": f"RetailersWish, {plan['name']} plan, {period}",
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
