"""Attendance, advances and salaries."""

from calendar import monthrange
from datetime import date, timedelta
from uuid import uuid4

import pytest
from test_accounts import balance

from app.core import today
from app.payroll import Terms, Worked, taken_off, worked

NOV = date(2026, 11, 1)  # 30 days, and the 1st is a Sunday.
START = date(2026, 1, 1)


def terms(starts=START, pay_type="monthly", amount=3000000, **more):
    return Terms(**{"starts": starts, "pay_type": pay_type, "amount": amount, "basic": None, "overtime_rate": 0,
                    "pf": False, "esi": False, "ptax": 0, **more})


def month(*more_terms, joined=START, left_on=None, weekly_off=None, marks=None):
    return worked(NOV, joined, left_on, weekly_off, list(more_terms) or [terms()], marks or {})


# ---- The sums ----


def test_a_monthly_salary_is_whole_unless_someone_was_absent():
    assert month().salary == 3000000
    marks = {date(2026, 11, 2): ("absent", 0), date(2026, 11, 3): ("half", 0), date(2026, 11, 4): ("leave", 0)}
    found = month(marks=marks)
    assert found.salary == 3000000 - 150000
    assert (found.days["absent"], found.days["half"], found.days["leave"], found.days["unmarked"]) == (1, 1, 1, 27)
    assert found.half_days == 57


def test_joining_or_leaving_in_the_month_pays_only_those_days():
    assert month(joined=date(2026, 11, 21)).salary == 1000000
    assert month(left_on=date(2026, 11, 3)).salary == 300000


def test_a_raise_in_the_month_counts_from_its_day():
    assert month(terms(), terms(date(2026, 11, 16), amount=6000000)).salary == 1500000 + 3000000


def test_daily_wages_are_paid_only_for_marked_days():
    marks = {date(2026, 11, 2): ("present", 90), date(2026, 11, 3): ("half", 0), date(2026, 11, 4): ("off", 0),
             date(2026, 11, 5): ("leave", 0), date(2026, 11, 6): ("absent", 0)}
    found = month(terms(pay_type="daily", amount=50000, overtime_rate=8000), marks=marks)
    assert found.salary == 125000
    assert found.overtime == 12000


def test_the_weekly_day_off_is_known_without_a_mark():
    found = month(weekly_off=6)
    assert (found.days["off"], found.days["unmarked"], found.salary) == (5, 25, 3000000)
    worked_sunday = month(terms(pay_type="daily", amount=50000), weekly_off=6, marks={NOV: ("present", 0)})
    assert worked_sunday.salary == 50000


def test_days_without_a_salary_are_reported():
    assert month(terms(date(2026, 11, 11))).no_terms == 10


def sums(total, basic=None, half_days=60, **more):
    return taken_off(terms(**more), Worked(salary=total, basic=total if basic is None else basic, half_days=half_days), total)


def test_pf_is_12_percent_up_to_the_ceiling():
    assert sums(2000000, pf=True) == {"pf": 240000, "employer_pf": 240000, "esi": 0, "employer_esi": 0, "ptax": 0,
                                       "tds": 0, "wages": 2000000}
    assert sums(4000000, pf=True)["pf"] == 300000


def test_wages_are_never_less_than_half_of_the_pay():
    assert sums(2000000, basic=1500000, pf=True)["pf"] == 180000
    assert sums(2000000, basic=400000, pf=True)["pf"] == 120000


def test_esi_is_rounded_up_to_the_next_rupee():
    found = sums(1500100, esi=True)
    assert (found["esi"], found["employer_esi"]) == (11300, 48800)
    assert sums(500000, esi=True)["esi"] == 0  # At most 176 rupees a day: only the shop pays.
    assert sums(500000, esi=True)["employer_esi"] == 16300


def test_professional_tax_needs_a_salary():
    assert sums(2000000, ptax=20000)["ptax"] == 20000
    assert sums(0, ptax=20000)["ptax"] == 0


# ---- Through the server ----

LAST = today().replace(day=1) - timedelta(days=1)  # The last day of last month.
MONTH = f"{LAST:%Y-%m}"
FIRST = LAST.replace(day=1)
DAYS = monthrange(LAST.year, LAST.month)[1]


def employ(shop, name="Ravi", pay=None, **more):
    person = str(uuid4())
    shop.ok("POST", "/api/employees", json={
        "id": person, "name": name, "store_id": shop.ok("GET", "/api/stores")[0]["id"], "joined": "2025-04-01", **more})
    if pay is not False:
        shop.ok("POST", f"/api/employees/{person}/pay", json={
            "id": str(uuid4()), "starts": "2025-04-01", "pay_type": "monthly", "amount": DAYS * 100000, **(pay or {})})
    return person


def row(shop, person, month=MONTH):
    return next(one for one in shop.ok("GET", f"/api/salaries?month={month}")["people"] if one["id"] == person)


def slip(shop, person, **more):
    body = {"id": str(uuid4()), "employee_id": person, "bonus": 0, "deduction": 0, "recover": None, "note": "", **more}
    if "net" not in body:
        body["net"] = shop.ok("POST", "/api/payslips/preview", json={"month": MONTH, "slip": {**body, "net": 0}})["net"]
    return body


def make(shop, *slips):
    return shop.owner.post("/api/payslips", json={"month": MONTH, "slips": list(slips)})


def give(shop, person, amount, kind="given", method="cash", **more):
    body = {"id": str(uuid4()), "employee_id": person, "kind": kind, "method": method, "amount": amount, **more}
    shop.ok("POST", "/api/staff-advances", json=body)
    return body["id"]


def pay(shop, person, amount, method="bank"):
    body = {"id": str(uuid4()), "employee_id": person, "method": method, "amount": amount}
    return body["id"], shop.owner.post("/api/salary-payments", json=body)


def advance_of(shop, person):
    return next(one["balance"] for one in shop.ok("GET", "/api/staff-advances") if one["id"] == person)


def mark(shop, person, day, status, overtime=0, who=None):
    return (who or shop.owner).post("/api/attendance", json={
        "day": str(day), "marks": [{"employee_id": person, "status": status, "overtime": overtime}]})


def uneven(shop, admin):
    return admin.execute(
        "SELECT voucher FROM postings p JOIN businesses b ON b.id = p.business_id WHERE b.code = %s "
        "GROUP BY voucher HAVING sum(amount) <> 0 "
        "OR sum(amount) FILTER (WHERE account = 'clearing') <> 0", (shop.code,)).fetchall()


def test_attendance_can_be_corrected_until_the_salary_is_made(shop):
    ravi = employ(shop)
    assert mark(shop, ravi, LAST, "absent").status_code == 204
    assert mark(shop, ravi, LAST, "half", 30).status_code == 204
    found = shop.ok("GET", f"/api/attendance?month={MONTH}")
    assert [(one["employee_id"], one["day"], one["status"], one["overtime"]) for one in found["marks"]] == [
        (ravi, str(LAST), "half", 30)]
    assert mark(shop, ravi, LAST, None).status_code == 204
    assert shop.ok("GET", f"/api/attendance?month={MONTH}")["marks"] == []
    made = slip(shop, ravi)
    assert make(shop, made).status_code == 204
    assert mark(shop, ravi, LAST, "absent").status_code == 409
    shop.ok("POST", f"/api/payslips/{made['id']}/cancel")
    assert mark(shop, ravi, LAST, "absent").status_code == 204


def test_attendance_only_for_days_they_worked_here(shop):
    ravi = employ(shop, joined=str(today()), pay=False)
    assert mark(shop, ravi, today() - timedelta(days=1), "present").status_code == 422
    assert mark(shop, ravi, today() + timedelta(days=1), "present").status_code == 422
    assert mark(shop, ravi, today() + timedelta(days=1), "leave").status_code == 204


def test_salary_from_attendance_to_payment(shop, admin):
    ravi = employ(shop, pay={"pay_to": "ravi@upi", "overtime_rate": 10000, "pf": True, "esi": True, "ptax": 20000, "amount": DAYS * 50000})
    mark(shop, ravi, FIRST, "absent")
    mark(shop, ravi, LAST, "present", 120)
    advance = give(shop, ravi, 300000)
    assert shop.ok("GET", "/api/closing")["now"]["expected"] == -300000
    shop.ok("PATCH", f"/api/staff-advances/{ravi}", json={"advance_cut": 100000})

    before = row(shop, ravi)
    assert before["pay_to"] == "ravi@upi"
    earned = (DAYS - 1) * 50000 + 20000
    assert (before["salary"], before["overtime"], before["recovered"], before["payslip"]) == (
        (DAYS - 1) * 50000, 20000, 100000, None)
    made = slip(shop, ravi, bonus=50000, deduction=10000)
    assert make(shop, made).status_code == 204
    assert make(shop, made).status_code == 204  # A second click.
    assert make(shop, slip(shop, ravi, net=made["net"])).status_code == 409

    after = row(shop, ravi)["payslip"]
    assert after["gross"] == earned + 50000 - 10000
    assert after["net"] == after["gross"] - after["pf"] - after["esi"] - 20000 - 100000 == made["net"]
    assert advance_of(shop, ravi) == 200000
    assert balance(shop, "expense:Salaries") == after["gross"]
    assert balance(shop, "staff_funds") == after["employer_pf"] + after["employer_esi"]
    assert balance(shop, "pf_due") == -after["pf"] - after["employer_pf"]
    assert balance(shop, "esi_due") == -after["esi"] - after["employer_esi"]
    assert balance(shop, "ptax_due") == -20000
    assert balance(shop, "salaries_due") == -after["net"]
    assert balance(shop, "staff_advances") == 200000

    assert pay(shop, ravi, after["net"] + 100)[1].status_code == 409
    assert pay(shop, ravi, 100000)[1].status_code == 204
    wrong, reply = pay(shop, ravi, after["net"] - 100000)
    assert reply.status_code == 204
    assert row(shop, ravi)["due"] == balance(shop, "salaries_due") == 0
    assert shop.owner.post(f"/api/payslips/{made['id']}/cancel").status_code == 409
    for _ in range(2):
        shop.ok("POST", f"/api/salary-payments/{wrong}/cancel")
    assert row(shop, ravi)["due"] == after["net"] - 100000
    assert shop.owner.post(f"/api/staff-advances/{advance}/cancel").status_code == 409  # Partly taken back.
    assert uneven(shop, admin) == []


def test_a_cancelled_payslip_leaves_no_trace_in_the_books(shop, admin):
    ravi = employ(shop, pay={"pf": True})
    give(shop, ravi, 50000)
    made = slip(shop, ravi)
    assert make(shop, made).status_code == 204
    for _ in range(2):
        shop.ok("POST", f"/api/payslips/{made['id']}/cancel")
    assert advance_of(shop, ravi) == balance(shop, "staff_advances") == 50000
    assert balance(shop, "expense:Salaries") == balance(shop, "pf_due") == balance(shop, "salaries_due") == 0
    end = f"{LAST}"
    old = shop.ok("GET", f"/api/reports/books?start={end}&end={end}")["profit_and_loss"]
    assert old["net_profit"] == 0  # The month itself is right again, not only today.
    assert make(shop, slip(shop, ravi)).status_code == 204
    assert uneven(shop, admin) == []


def test_a_locked_month_takes_no_payslip_and_loses_none(shop):
    ravi, meena = employ(shop), employ(shop, "Meena")
    made = slip(shop, ravi)
    assert make(shop, made).status_code == 204
    shop.ok("POST", "/api/books-lock", json={"until": str(LAST)})
    assert make(shop, slip(shop, meena)).status_code == 409
    assert shop.owner.post(f"/api/payslips/{made['id']}/cancel").status_code == 409
    shop.ok("POST", "/api/books-lock", json={"until": None})
    shop.ok("POST", f"/api/payslips/{made['id']}/cancel")


def test_the_salary_is_a_cost_of_its_own_month(shop):
    ravi = employ(shop)
    assert make(shop, slip(shop, ravi)).status_code == 204
    period = f"start={FIRST}&end={LAST}"
    assert shop.ok("GET", f"/api/reports/books?{period}")["profit_and_loss"]["net_profit"] == -DAYS * 100000
    names = shop.owner.get(f"/api/reports/tally?{period}&what=masters").text
    assert "Salaries" in names and "Ravi" not in names
    assert "Journal" in shop.owner.get(f"/api/reports/tally?{period}&what=vouchers").text


def test_figures_that_changed_since_they_were_shown_are_refused(shop):
    ravi = employ(shop)
    seen = slip(shop, ravi)
    mark(shop, ravi, LAST, "absent")
    assert make(shop, seen).status_code == 409


def test_no_payslip_before_the_month_ends_unless_they_left(shop):
    ravi = employ(shop)
    body = {"id": str(uuid4()), "employee_id": ravi, "net": 0}
    now = f"{today():%Y-%m}"
    if (today() + timedelta(days=1)).day != 1:
        assert shop.owner.post("/api/payslips", json={"month": now, "slips": [body]}).status_code == 422
    shop.ok("PATCH", f"/api/employees/{ravi}", json={"left_on": str(today())})
    body["net"] = row(shop, ravi, now)["net"]
    assert body["net"] > 0
    assert shop.owner.post("/api/payslips", json={"month": now, "slips": [body]}).status_code == 204
    assert shop.owner.post("/api/payslips", json={"month": "2026-08", "slips": [body]}).status_code == 422


def test_one_bad_payslip_stops_them_all(shop):
    ravi, meena = employ(shop), employ(shop, "Meena", pay=False)
    reply = make(shop, slip(shop, ravi), slip(shop, meena, net=0))
    assert reply.status_code == 422 and "Meena" in reply.json()["detail"]
    assert row(shop, ravi)["payslip"] is None


def test_no_more_is_taken_off_than_was_earned(shop):
    ravi = employ(shop)
    assert make(shop, slip(shop, ravi, deduction=DAYS * 100000 + 100, net=0)).status_code == 422
    give(shop, ravi, DAYS * 200000)
    assert row(shop, ravi)["net"] == 0
    assert make(shop, slip(shop, ravi, recover=DAYS * 200000 + 1, net=0)).status_code == 422


def test_advances(shop, admin):
    ravi = employ(shop)
    give(shop, ravi, 70000, kind="opening", method=None)
    wrong = give(shop, ravi, 10000, method="upi")
    give(shop, ravi, 20000, kind="repaid")
    assert advance_of(shop, ravi) == 60000
    shop.ok("POST", f"/api/staff-advances/{wrong}/cancel")
    assert advance_of(shop, ravi) == balance(shop, "staff_advances") == 50000
    assert balance(shop, "upi") == 0
    assert balance(shop, "cash") == 20000
    too_much = {"id": str(uuid4()), "employee_id": ravi, "kind": "repaid", "method": "cash", "amount": 50001}
    assert shop.owner.post("/api/staff-advances", json=too_much).status_code == 409
    kinds = [(one["kind"], one["amount"], one["cancelled"]) for one in shop.ok("GET", f"/api/staff-advances/{ravi}")]
    assert kinds == [("repaid", -20000, False), ("given", 10000, True), ("opening", 70000, False)]
    assert uneven(shop, admin) == []


def test_commission_goes_into_the_salary(shop):
    seller = str(uuid4())
    shop.ok("POST", "/api/salespeople", json={"id": seller, "name": "Ravi", "commission_bp": 500})
    ravi = employ(shop, pay={"salesperson_id": seller})
    soap = shop.item("Soap", 10000)
    shop.sell((soap, 5000), salesperson_id=seller)
    assert row(shop, ravi, f"{today():%Y-%m}")["commission"] == 2500
    assert row(shop, ravi)["commission"] == 0


def test_staff_see_only_their_own_pay(shop):
    login = shop.add("ravi")
    ravi = employ(shop, pay={"user_id": login})
    meena = employ(shop, "Meena")
    assert make(shop, slip(shop, ravi), slip(shop, meena)).status_code == 204
    browser = shop.sign_in("ravi")
    assert browser.get("/api/me").json()["on_payroll"] is True
    mine = browser.get("/api/me/pay").json()
    assert (mine["name"], len(mine["payslips"]), mine["due"]) == ("Ravi", 1, DAYS * 100000)
    assert browser.get(f"/api/salaries?month={MONTH}").status_code == 403
    assert shop.owner.get("/api/me").json()["on_payroll"] is False
    assert shop.owner.get("/api/me/pay").status_code == 404


def test_a_login_or_salesperson_belongs_to_one_employee(shop):
    login = shop.add("ravi")
    employ(shop, pay={"user_id": login})
    meena = employ(shop, "Meena")
    again = {"id": str(uuid4()), "starts": "2026-01-01", "pay_type": "daily", "amount": 100, "user_id": login}
    assert shop.owner.post(f"/api/employees/{meena}/pay", json=again).status_code == 409


def test_manager_runs_attendance_and_advances_without_seeing_salaries(shop):
    ravi = employ(shop)
    assert make(shop, slip(shop, ravi)).status_code == 204
    assert pay(shop, ravi, 100000)[1].status_code == 204
    shop.add("maya", "Manager")
    manager = shop.sign_in("maya")
    assert mark(shop, ravi, today(), "present", who=manager).status_code == 204
    assert manager.get("/api/staff-advances").status_code == 200
    assert manager.get(f"/api/salaries?month={MONTH}").status_code == 403
    assert manager.get(f"/api/employees/{ravi}/pay").status_code == 403
    listed = manager.get("/api/employees").json()
    assert [one["name"] for one in listed] == ["Ravi"]
    assert not {"amount", "due", "user_id"} & set(listed[0])
    # The day book must add up for them too, but does not say whose salary it was.
    period = f"start={today()}&end={today()}"
    [entry] = manager.get(f"/api/daybook?{period}").json()["entries"]
    assert (entry["kind"], entry["amount"], entry["party"], entry["note"]) == ("salary", -100000, "", "Salary")
    assert shop.ok("GET", f"/api/daybook?{period}")["entries"][0]["party"] == "Ravi"


def test_someone_limited_to_one_store_reaches_only_its_staff(shop):
    first = shop.ok("GET", "/api/stores")[0]["id"]
    second = shop.ok("POST", "/api/stores", json={"name": "Second"})["id"]
    here, there = employ(shop, "Here", store_id=first), employ(shop, "There", store_id=second)
    shop.ok("POST", "/api/users", json={
        "username": "maya", "name": "Maya", "role_id": shop.role("Manager"), "store_id": first, "password": "correct horse"})
    manager = shop.sign_in("maya")
    assert [one["name"] for one in manager.get("/api/employees").json()] == ["Here"]
    assert mark(shop, there, today(), "present", who=manager).status_code == 404
    assert manager.patch(f"/api/employees/{here}", json={"store_id": second}).status_code == 403
    assert manager.patch(f"/api/employees/{there}", json={"name": "X"}).status_code == 404
    mark(shop, there, today(), "present")
    assert manager.get(f"/api/attendance?month={today():%Y-%m}").json()["marks"] == []


def test_who_can_only_look_gets_no_list_of_logins(shop):
    ravi = employ(shop)
    shop.add("asha", "Accountant")
    seen = shop.sign_in("asha").get(f"/api/employees/{ravi}/pay").json()
    assert len(seen["terms"]) == 1
    assert seen["users"] == seen["salespeople"] == []
    assert len(shop.ok("GET", f"/api/employees/{ravi}/pay")["users"]) == 2


def test_another_shop_cannot_touch_our_staff(shop, other_shop):
    ravi = employ(shop)
    assert other_shop.ok("GET", "/api/employees") == []
    assert mark(shop, ravi, today(), "present", who=other_shop.owner).status_code == 404
    assert other_shop.owner.get(f"/api/employees/{ravi}/pay").status_code == 404


@pytest.mark.parametrize("change", [{"basic": 100000000000}, {"starts": "2024-01-01"}, {"amount": 0}])
def test_wrong_pay_details_are_refused(shop, change):
    ravi = employ(shop)
    body = {"id": str(uuid4()), "starts": "2026-01-01", "pay_type": "monthly", "amount": 100, **change}
    assert shop.owner.post(f"/api/employees/{ravi}/pay", json=body).status_code == 422
