"""Leave balances, late marks, work on days off, leave requests, leaving, and money staff spend for the shop."""

from datetime import date, timedelta
from uuid import uuid4

import pytest
from test_accounts import balance
from test_payroll import MONTH, employ, make, mark, month, row, slip, terms

from app.core import today
from app.leave import years_for_gratuity

SUNDAY, MONDAY = date(2026, 11, 1), date(2026, 11, 2)
FIRST = date.fromisoformat(f"{MONTH}-01")


def test_work_on_a_day_off_is_paid_on_top_when_the_shop_says_so():
    marks = {SUNDAY: ("present", 0)}
    assert month(weekly_off=6, marks=marks).salary == 3000000
    more = worked_month(marks)
    assert (more.salary, more.extra_halves) == (3100000, 2)
    # Half a day is a day off and half a day of work, and never less than the day off itself.
    assert worked_month({SUNDAY: ("half", 0)}).salary == 3050000
    assert month(weekly_off=6, marks={SUNDAY: ("half", 0)}).salary == 3000000
    # Someone paid by the day gets the day anyway.
    assert worked_month(marks, terms(pay_type="daily", amount=50000)).salary == 50000


def worked_month(marks, *more_terms):
    from app.payroll import worked
    return worked(date(2026, 11, 1), date(2026, 1, 1), None, 6, list(more_terms) or [terms()], marks, pay_off_work=True)


def test_every_third_late_mark_costs_half_a_day():
    from app.payroll import worked
    late = {MONDAY + timedelta(days=n): ("present", 0, 10) for n in range(7)}
    found = worked(date(2026, 11, 1), date(2026, 1, 1), None, None, [terms()], late, late_marks=3)
    assert (found.late, found.late_halves, found.salary) == (7, 2, 2900000)
    assert worked(date(2026, 11, 1), date(2026, 1, 1), None, None, [terms()], late).salary == 3000000


def test_half_leave_is_paid_in_full():
    assert month(marks={MONDAY: ("half_leave", 0)}).salary == 3000000


@pytest.mark.parametrize("joined, left_on, years", [
    (date(2021, 4, 1), date(2026, 3, 30), 0), (date(2021, 4, 1), date(2026, 3, 31), 5), (date(2021, 4, 1), date(2026, 9, 30), 5),
    (date(2021, 4, 1), date(2026, 10, 1), 6), (date(2021, 4, 1), date(2026, 11, 15), 6), (date(2010, 1, 1), date(2026, 12, 31), 17),
])
def test_years_that_count_for_gratuity(joined, left_on, years):
    assert years_for_gratuity(joined, left_on) == years


def left(shop, person, day):
    found = shop.ok("GET", f"/api/attendance?month={day:%Y-%m}")["employees"]
    return next(one["leave_left"] for one in found if one["id"] == person) / 2


def test_leave_is_shared_out_carried_over_and_used(shop):
    person = employ(shop, leave_days=12, leave_carry=5, leave_brought=3)
    year = today().year
    assert left(shop, person, date(year, 1, 1)) == 15
    mark(shop, person, today(), "leave")
    mark(shop, person, today() - timedelta(days=1), "half_leave") if today().day > 1 else None
    used = 1.5 if today().day > 1 else 1
    assert left(shop, person, today()) == 15 - used
    # Only five unused days go on into the next year.
    assert left(shop, person, date(year + 1, 1, 1)) == 17
    # Someone who joined in the middle of the year gets their share.
    late = employ(shop, "Sita", joined=f"{year}-07-01", pay=False, leave_days=12)
    assert left(shop, late, date(year, 12, 1)) == 6


def test_work_on_a_day_off_earns_leave(shop):
    person = employ(shop, weekly_off=today().weekday(), off_work="leave")
    mark(shop, person, today(), "present")
    assert left(shop, person, today()) == 1


def test_leave_is_asked_for_and_answered(shop):
    shop.add("ravi")
    person = employ(shop, leave_days=10)
    user = next(one["id"] for one in shop.ok("GET", "/api/users") if one["username"] == "ravi")
    shop.ok("POST", f"/api/employees/{person}/pay", json={
        "id": str(uuid4()), "starts": "2025-04-01", "pay_type": "monthly", "amount": 3000000, "user_id": user})
    ravi = shop.sign_in("ravi")
    first = today() + timedelta(days=3)
    asked = {"id": str(uuid4()), "first": f"{first}", "last": f"{first + timedelta(days=1)}", "reason": "Wedding"}
    assert ravi.post("/api/me/leave", json=asked).status_code == 204
    assert ravi.post("/api/me/leave", json={**asked, "id": str(uuid4())}).status_code == 409
    assert ravi.get("/api/leave-requests").status_code == 403
    [waiting] = shop.ok("GET", "/api/leave-requests")
    assert (waiting["name"], waiting["leave_left"], waiting["approved"]) == ("Ravi", 20, None)
    shop.ok("POST", f"/api/leave-requests/{asked['id']}/answer", json={"approved": True})
    shop.ok("POST", f"/api/leave-requests/{asked['id']}/answer", json={"approved": True})
    mine = ravi.get("/api/me/pay").json()
    assert mine["leave"][0]["approved"] is True
    marked = [m["day"] for m in shop.ok("GET", f"/api/attendance?month={first:%Y-%m}")["marks"]]
    assert f"{first}" in marked
    assert ravi.delete(f"/api/me/leave/{asked['id']}").status_code == 409
    # Coming and going are shown beside the marks.
    for going in (False, True):
        assert ravi.post("/api/me/clock", json={"id": str(uuid4()), "going": going}).status_code == 204
    [clock] = shop.ok("GET", f"/api/attendance?month={today():%Y-%m}")["clock"]
    assert clock["came"] < clock["went"]


def test_someone_without_an_employee_record_cannot_ask(shop):
    shop.add("ravi")
    ravi = shop.sign_in("ravi")
    assert ravi.post("/api/me/clock", json={"id": str(uuid4()), "going": False}).status_code == 404


def test_the_last_payslip_settles_everything(shop):
    end = FIRST + timedelta(days=9)
    person = employ(shop, joined="2019-01-01", leave_days=0, leave_brought=4,
                    pay={"starts": "2019-01-01", "amount": 2600000, "basic": 1300000, "pf": True})
    shop.ok("POST", "/api/staff-advances", json={"id": str(uuid4()), "employee_id": person, "kind": "given", "method": "cash", "amount": 500000})
    shop.ok("PATCH", f"/api/staff-advances/{person}", json={"advance_cut": 100000})
    assert shop.owner.get(f"/api/employees/{person}/leaving").status_code == 409
    key = {"id": str(uuid4()), "kind": "thing", "name": "Shop key"}
    shop.ok("POST", f"/api/employees/{person}/things", json=key)
    shop.ok("PATCH", f"/api/employees/{person}", json={"left_on": f"{end}"})
    found = shop.ok("GET", f"/api/employees/{person}/leaving")
    assert (found["leave_left"], found["leave_pay"], found["years"], found["things"]) == (8, 400000, 8, ["Shop key"])
    assert found["gratuity"] == 1300000 * 15 * 8 // 26
    before = row(shop, person)
    shop.ok("POST", "/api/staff-extras", json={"id": str(uuid4()), "employee_ids": [person], "day": f"{end}",
                                               "amount": found["gratuity"], "note": "Gratuity", "kind": "leaving"})
    after = row(shop, person)
    assert (after["pf"], after["recovered"]) == (before["pf"], 500000)  # no PF on it, and the whole advance comes back
    assert after["gross"] == before["gross"] + found["gratuity"]
    assert make(shop, slip(shop, person)).status_code == 204
    assert row(shop, person)["payslip"]["extras"] == [{"note": "Gratuity", "amount": found["gratuity"]}]


def test_a_raise_for_months_that_are_paid_already(shop):
    person = employ(shop, pay={"amount": 3000000})
    assert make(shop, slip(shop, person)).status_code == 204
    shop.ok("POST", f"/api/employees/{person}/pay", json={
        "id": str(uuid4()), "starts": f"{FIRST}", "pay_type": "monthly", "amount": 3300000})
    path = f"/api/employees/{person}/arrears?since={FIRST}"
    assert shop.ok("GET", path) == {"arrears": 300000}
    shop.ok("POST", "/api/staff-extras", json={"id": str(uuid4()), "employee_ids": [person], "day": f"{today()}",
                                               "amount": 300000, "note": "Raise", "kind": "arrears"})
    assert shop.ok("GET", path) == {"arrears": 0}


def test_what_staff_spend_for_the_shop_is_owed_to_them(shop):
    person = employ(shop, pay=False)
    shop.ok("POST", "/api/staff-advances", json={"id": str(uuid4()), "employee_id": person, "kind": "given", "method": "cash", "amount": 20000})
    drawer = balance(shop, "cash")
    spent = {"id": str(uuid4()), "method": "cash", "amount": 50000, "category": "Fuel", "note": "Delivery", "employee_id": person}
    for _ in range(2):
        shop.ok("POST", "/api/expenses", json=spent)
    assert shop.owner.post("/api/expenses", json={**spent, "id": str(uuid4()), "method": "bank"}).status_code == 422
    assert (balance(shop, "cash"), balance(shop, "expense:Fuel")) == (drawer, 50000)
    assert (balance(shop, "staff_advances"), balance(shop, "salaries_due"), balance(shop, "clearing")) == (0, -30000, 0)
    paid = str(uuid4())
    shop.ok("POST", "/api/salary-payments", json={"id": paid, "employee_id": person, "method": "bank", "amount": 30000})
    assert shop.owner.post(f"/api/expenses/{spent['id']}/cancel").status_code == 409
    shop.ok("POST", f"/api/salary-payments/{paid}/cancel")
    shop.ok("POST", f"/api/expenses/{spent['id']}/cancel")
    assert (balance(shop, "cash"), balance(shop, "expense:Fuel"), balance(shop, "salaries_due"),
            balance(shop, "staff_advances"), balance(shop, "clearing")) == (drawer, 0, 0, 20000, 0)


def test_papers_that_end_are_on_the_list_of_licences(shop):
    person = employ(shop, pay=False)
    paper = {"id": str(uuid4()), "kind": "paper", "name": "Driving licence", "number": "DL1", "until": f"{today() + timedelta(days=20)}"}
    shop.ok("POST", f"/api/employees/{person}/things", json=paper)
    [found] = shop.ok("GET", "/api/licences")
    assert (found["of"], found["name"], found["what"]) == ("employee", "Ravi", "Driving licence")
    shop.ok("DELETE", f"/api/staff-things/{paper['id']}")
    assert shop.ok("GET", "/api/licences") == []


def test_professional_tax_of_february(shop):
    from app.payroll import Terms
    assert Terms(starts=FIRST, pay_type="monthly", amount=1, basic=None, overtime_rate=0, pf=False, esi=False, ptax=20000, ptax_feb=30000).ptax_feb == 30000


def test_the_owner_sets_how_many_late_marks_cost_half_a_day(shop):
    shop.ok("PATCH", "/api/business", json={"late_marks": 1})
    person = employ(shop, pay={"amount": 3000000})
    shop.ok("POST", "/api/attendance", json={"day": f"{FIRST}", "marks": [{"employee_id": person, "status": "present", "late": 15}]})
    found = row(shop, person)
    assert (found["late"], found["late_halves"]) == (1, 1)
    assert found["salary"] < 3000000


def test_the_evening_summary_says_what_waits(shop):
    import os
    from uuid import UUID

    import psycopg
    from psycopg.rows import dict_row

    from app.automatic import summary_text
    from app.db import act_as
    from app.jobs import caller_for

    person = employ(shop, pay=False)
    shop.ok("POST", "/api/expenses", json={"id": str(uuid4()), "method": "cash", "amount": 50000, "category": "Fuel", "employee_id": person})
    business, user = UUID(shop.ok("GET", "/api/business")["id"]), UUID(shop.ok("GET", "/api/users")[0]["id"])
    with psycopg.connect(os.environ["ADMIN_DATABASE_URL"], row_factory=dict_row) as db:
        act_as(db, business, user)
        db.execute("SET ROLE retailerswish_app")
        text = summary_text(caller_for(db, business, user))
    assert "Expenses: ₹500" in text and "Salaries still to pay: ₹500" in text
