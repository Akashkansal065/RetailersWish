"""The cash forecast."""

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from test_stores import person, two  # noqa: F401

from app.core import today
from app.forecast import later


def day(offset=0):
    return str(today() + timedelta(days=offset))


def cheque(shop, party, amount, offset=0):
    body = {"id": str(uuid4()), "party_id": party, "number": str(uuid4().int)[:6], "day": day(offset), "amount": amount}
    shop.ok("POST", "/api/cheques", json=body)
    return body["id"]


@pytest.fixture
def lending(shop):
    """Ram owes 500 rupees for a bill of 20 days ago."""
    shop.soap = shop.item("Soap", 10_000)
    shop.ram = shop.party("customer", "Ram", credit_days=30)
    shop.sell((shop.soap, 5000), party=shop.ram, paid=[], at=datetime.now(UTC) - timedelta(days=20))
    return shop


def test_a_day_in_a_later_month():
    assert later(date(2026, 12, 31), 2) == date(2027, 2, 28)
    assert later(date(2026, 12, 5), -12) == date(2025, 12, 5)
    assert later(date(2026, 1, 31), -1) == date(2025, 12, 31)


def test_dues_cheques_and_plans_land_in_their_weeks(lending):
    shop = lending
    # Of Ram's 500, a cheque in 3 weeks covers 300, and 200 is due in 10 days.
    cheque(shop, shop.ram, 30_000, 21)
    shop.party("customer", "Undated", opening=7000)
    late = shop.party("customer", "Late", credit_days=5)
    shop.sell((shop.soap, 900), party=late, paid=[], at=datetime.now(UTC) - timedelta(days=20))
    gupta = shop.party("supplier", "Gupta", opening=80_000, credit_days=15)
    cheque(shop, gupta, 50_000, 2)
    shop.party("supplier", "No days", opening=5000)
    plan = str(uuid4())
    body = {"name": "Loan", "day": day(1), "monthly": True, "amount": -12_000}
    shop.ok("PUT", f"/api/cash-plans/{plan}", json=body)
    found = shop.ok("GET", "/api/forecast?weeks=5")
    assert [week["customers"] for week in found["weeks"]] == [0, 20_000, 0, 30_000, 0]
    assert [week["suppliers"] for week in found["weeks"]] == [-50_000, 0, -30_000, 0, -5000]
    assert found["undated"] == 7000
    assert found["late"] == 9000
    assert found["weeks"][0]["planned"] == -12_000
    assert sum(week["planned"] for week in found["weeks"]) == -24_000
    assert found["now"] == 0
    assert found["weeks"][0]["balance"] == -62_000 + found["weeks"][0]["sales"]
    kinds = {one["kind"] for one in found["dated"]}
    assert {"customer", "supplier", "cheque_customer", "cheque_supplier", "plan"} <= kinds
    shop.ok("DELETE", f"/api/cash-plans/{plan}")
    assert shop.ok("GET", "/api/cash-plans") == []
    changes = [one for one in shop.ok("GET", "/api/changes") if one["table_name"] == "cash_plans"]
    assert len(changes) == 2


def test_the_usual_pace_and_expenses(shop, admin):
    soap = shop.item("Soap", 10_000)
    for back in range(1, 15):
        shop.sell((soap, 1000), at=datetime.now(UTC) - timedelta(days=back))
    rent = str(uuid4())
    shop.ok("POST", "/api/expenses", json={"id": rent, "method": "bank", "amount": 40_000, "category": "Rent"})
    shop.ok("POST", "/api/expenses", json={"id": str(uuid4()), "method": "cash", "amount": 9000, "category": "Cash put in the bank"})
    wrong = str(uuid4())
    shop.ok("POST", "/api/expenses", json={"id": wrong, "method": "cash", "amount": 7000, "category": "Tea"})
    shop.ok("POST", f"/api/expenses/{wrong}/cancel")
    found = shop.ok("GET", "/api/forecast?weeks=13")
    assert found["pace_days"] == 14
    assert {week["sales"] for week in found["weeks"]} == {70_000}
    assert found["now"] == 140_000 - 40_000
    # Rent comes on the same day of the next two or three months.
    months = [n for n in range(1, 4) if later(today(), n) <= today() + timedelta(days=90)]
    assert sum(week["expenses"] for week in found["weeks"]) == -40_000 * len(months)
    assert found["weeks"][-1]["balance"] == found["now"] + 13 * 70_000 - 40_000 * len(months)


def test_gst_of_last_month_is_due_on_the_twentieth(shop):
    shop.regular_gst()
    soap = shop.item("Soap", 11_800, gst=1800)
    last_month = datetime.now(UTC).replace(day=1, hour=9) - timedelta(days=3)
    shop.sell((soap, 1000), at=last_month)
    found = [one for one in shop.ok("GET", "/api/forecast?weeks=13")["dated"] if one["kind"] == "gst"]
    assert found
    assert {one["amount"] for one in found} == {-1800}
    assert {one["day"][-2:] for one in found} == {"20"}


def test_expenses_that_enter_themselves_are_not_counted_twice(shop):
    first = today() + timedelta(days=3)
    body = {"id": str(uuid4()), "category": "Rent", "amount": 40_000, "method": "bank", "day": first.day}
    shop.ok("POST", "/api/repeating-expenses", json=body)
    # The same amount of last month, entered by it, and new equipment that is bought once.
    shop.ok("POST", "/api/expenses", json={"id": str(uuid4()), "method": "bank", "amount": 40_000, "category": "Rent"})
    shop.ok("POST", "/api/expenses", json={"id": str(uuid4()), "method": "bank", "amount": 900_000, "category": "Equipment"})
    weeks = shop.ok("GET", "/api/forecast?weeks=4")["weeks"]
    assert [week["expenses"] for week in weeks] == [-40_000, 0, 0, 0]


def test_journals_that_repeat_are_planned_money(shop):
    due = today() + timedelta(days=9)
    for note, account, amount in (("Loan of the bank", "bank", -40000), ("Wear of the fridge", "equipment", -5000)):
        shop.ok("POST", "/api/repeating-journals", json={
            "id": str(uuid4()), "note": note, "day": due.day,
            "lines": [{"account": "interest", "amount": -amount}, {"account": account, "amount": amount}]})
    seen = shop.ok("GET", "/api/forecast?weeks=4")
    assert [(one["day"], one["name"], one["amount"]) for one in seen["dated"]] == [(str(due), "Loan of the bank", -40000)]
    assert [week["planned"] for week in seen["weeks"]] == [0, -40000, 0, 0]


def test_instalments_come_on_their_days(shop):
    ram = shop.party("customer", "Ram", opening=90_000)
    plan = {"id": str(uuid4()), "party_id": ram, "total": 90_000, "count": 3, "first_due": day(3)}
    shop.ok("POST", "/api/instalments", json=plan)
    cheque(shop, ram, 10_000, 1)
    found = shop.ok("GET", "/api/forecast?weeks=13")
    assert [one["amount"] for one in found["dated"] if one["kind"] == "instalment"] == [20_000, 30_000, 30_000]
    assert (found["undated"], found["late"]) == (0, 0)


def test_a_cheque_at_the_bank_counts_once(lending):
    one = cheque(lending, lending.ram, 50_000)
    before = lending.ok("GET", "/api/forecast?weeks=4")
    lending.ok("POST", f"/api/cheques/{one}/banked", json={})
    after = lending.ok("GET", "/api/forecast?weeks=4")
    assert (before["now"], after["now"]) == (0, 50_000)
    assert before["weeks"][0]["balance"] == after["weeks"][0]["balance"] == 50_000
    assert after["dated"] == []


def test_the_forecast_is_for_the_whole_business(two):  # noqa: F811
    assert person(two, "maya", "Manager", two.first).get("/api/forecast").status_code == 403
