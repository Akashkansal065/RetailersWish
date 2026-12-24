"""GST on expenses, reverse charge, and expenses that repeat."""

import os
from datetime import date, timedelta
from uuid import uuid4

from app import jobs
from app.core import today
from app.money import next_time


def expense(shop, amount=11800, tax=None, **more):
    body = {"id": str(uuid4()), "method": "bank", "amount": amount, "category": "Rent", **more}
    if tax is not None:
        body["tax"] = {"supplier": "Landlord", "gstin": "27ABCDE1234F1Z5", "bill_number": "7",
                       "bill_day": str(today()), "gst_bp": 1800, **tax}
    shop.ok("POST", "/api/expenses", json=body)
    return body


def books(shop):
    found = {a["code"]: a["balance"] for a in shop.ok("GET", "/api/accounts")["accounts"] if a["balance"]}
    assert sum(found.values()) == 0
    return found


def gst(shop):
    return shop.ok("GET", f"/api/reports/gst?start={today()}&end={today()}")["expenses"]


def test_tax_leaves_the_expense_and_comes_back_when_cancelled(shop):
    shop.regular_gst()
    body = expense(shop, tax={})
    shop.ok("POST", "/api/expenses", json=body)  # A second click changes nothing.
    assert books(shop) == {"bank": -11800, "in_cgst": 900, "in_sgst": 900, "expense:Rent": 10000}
    assert [(r["taxable"], r["cgst"], r["claimed"]) for r in gst(shop)] == [(10000, 900, True)]
    changed = {**body, "tax": {**body["tax"], "bill_number": "8"}}
    assert shop.owner.post("/api/expenses", json=changed).status_code == 409
    shop.ok("POST", f"/api/expenses/{body['id']}/cancel")
    assert books(shop) == {} and gst(shop) == []


def test_reverse_charge_is_owed_on_top(shop):
    shop.regular_gst()
    expense(shop, 10000, {"reverse": True, "gstin": None, "interstate": True})
    assert books(shop) == {"bank": -10000, "expense:Rent": 10000, "in_igst": 1800, "reverse_due": -1800}


def test_tax_that_is_not_claimed_stays_a_cost(shop):
    shop.regular_gst()
    expense(shop, tax={"claim": False})
    assert books(shop) == {"bank": -11800, "expense:Rent": 11800}
    expense(shop, 10000, {"claim": False, "reverse": True})
    assert books(shop) == {"bank": -21800, "expense:Rent": 23600, "reverse_due": -1800}


def test_only_registered_shops_enter_gst(shop):
    body = {"id": str(uuid4()), "method": "cash", "amount": 100, "category": "Rent", "tax": {
        "supplier": "X", "gstin": "27ABCDE1234F1Z5", "bill_number": "1", "bill_day": str(today()), "gst_bp": 1800}}
    assert shop.owner.post("/api/expenses", json=body).status_code == 422
    shop.regular_gst()
    body["tax"]["gstin"] = None
    assert shop.owner.post("/api/expenses", json=body).status_code == 422


def test_the_last_day_of_short_months():
    assert next_time(31, date(2027, 1, 31)) == date(2027, 2, 28)
    assert next_time(31, date(2027, 2, 28)) == date(2027, 3, 31)
    assert next_time(5, date(2026, 12, 24)) == date(2027, 1, 5)


def test_repeating_expenses_enter_once(shop, admin):
    body = {"id": str(uuid4()), "category": "Rent", "amount": 500, "method": "bank", "day": today().day}
    shop.ok("POST", "/api/repeating-expenses", json=body)
    admin.execute("UPDATE repeating_expenses SET next_on = %s WHERE id = %s", (
        next_time(today().day, today() - timedelta(days=33)), body["id"]))
    url = os.environ["ADMIN_DATABASE_URL"]
    jobs.run(url)
    jobs.run(url)
    assert books(shop) == {"bank": -1000, "expense:Rent": 1000}
    assert shop.ok("GET", "/api/repeating-expenses")[0]["next_on"] > str(today())
    shop.ok("POST", f"/api/repeating-expenses/{body['id']}/stop")
    assert shop.ok("GET", "/api/repeating-expenses") == []
