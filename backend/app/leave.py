"""Asking for leave, coming and going, papers and things of staff, and what someone gets when they leave."""

from datetime import date, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, model_validator

from app.core import Caller, SignedIn, every_store, needs, today
from app.employees import MARKS, Mark, Marks, find_employee, leave_left, mark_attendance, month_days
from app.fields import Name, Note
from app.payroll import RUPEE, SLIP, Run, staff_balances, to_rupee

router = APIRouter()

SeeMarks = Annotated[Caller, needs("staff.attendance.view")]
EditMarks = Annotated[Caller, needs("staff.attendance.edit")]
EditPeople = Annotated[Caller, needs("staff.employees.edit")]
SeeSalaries = Annotated[Caller, needs("staff.salaries.view")]


def myself(caller: Caller) -> dict:
    me = caller.db.execute("SELECT * FROM employees WHERE user_id = %s", (caller.user_id,)).fetchone()
    if not me:
        raise HTTPException(404, "Your login is not linked to an employee")
    return me


# ---- Asking for leave ----


class Request(BaseModel):
    id: UUID
    first: date
    last: date
    half: bool = False
    reason: Note = ""

    @model_validator(mode="after")
    def in_order(self):
        if not self.first <= self.last <= self.first + timedelta(days=60):
            raise ValueError("choose up to 60 days, with the first day first")
        if self.half and self.first != self.last:
            raise ValueError("half a day is one day")
        return self


REQUESTS = (
    "SELECT r.id, r.employee_id, e.name, s.name AS store, r.first, r.last, r.half, r.reason, r.at, r.approved, u.name AS answered_by "
    "FROM leave_requests r JOIN employees e ON e.id = r.employee_id JOIN stores s ON s.id = e.store_id "
    "LEFT JOIN users u ON u.id = r.answered_by "
)


@router.post("/api/me/leave", status_code=204)
def ask_leave(body: Request, caller: SignedIn):
    with every_store(caller):
        me = myself(caller)
        if body.first < max(me["joined"], today() - timedelta(days=31)) or (me["left_on"] and body.last > me["left_on"]):
            raise HTTPException(422, "The dates are wrong")
        if caller.db.execute(
            "SELECT 1 FROM leave_requests WHERE employee_id = %s AND id <> %s AND approved IS NOT false AND first <= %s AND last >= %s",
            (me["id"], body.id, body.last, body.first)).fetchone():
            raise HTTPException(409, "You already asked for one of these days")
        caller.db.execute(
            "INSERT INTO leave_requests (id, business_id, employee_id, first, last, half, reason) VALUES (%s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (id) DO NOTHING",
            (body.id, caller.business_id, me["id"], body.first, body.last, body.half, body.reason))


@router.delete("/api/me/leave/{request_id}", status_code=204)
def take_back_leave(request_id: UUID, caller: SignedIn):
    with every_store(caller):
        if not caller.db.execute("DELETE FROM leave_requests WHERE id = %s AND employee_id = %s AND approved IS NULL",
                                 (request_id, myself(caller)["id"])).rowcount:
            raise HTTPException(409, "This was answered already. Talk to whoever answered it.")


@router.get("/api/leave-requests")
def leave_requests(caller: SeeMarks):
    left = leave_left(caller, today())
    return [{**row, "leave_left": left.get(row["employee_id"], 0)} for row in caller.db.execute(
        REQUESTS + "WHERE r.approved IS NULL OR r.last >= current_date - 31 ORDER BY r.approved IS NOT NULL, r.first LIMIT 200")]


class Answer(BaseModel):
    approved: bool


@router.post("/api/leave-requests/{request_id}/answer", status_code=204)
def answer_leave(request_id: UUID, body: Answer, caller: EditMarks):
    """Yes marks the days as leave, except those on which nobody works anyway."""
    asked = caller.db.execute("SELECT * FROM leave_requests WHERE id = %s FOR UPDATE", (request_id,)).fetchone()
    if not asked:
        raise HTTPException(404, "Not found")
    if asked["approved"] is not None:
        if asked["approved"] == body.approved:
            return
        raise HTTPException(409, "This was answered already. Change the attendance instead.")
    if body.approved:
        person = find_employee(caller, asked["employee_id"])
        period = {"first": asked["first"], "last": asked["last"], "one": person["id"], "store": person["store_id"]}
        taken = {row["day"] for row in caller.db.execute(
            "SELECT day FROM holidays WHERE day BETWEEN %(first)s AND %(last)s AND (store_id IS NULL OR store_id = %(store)s)", period)}
        marked = caller.db.execute(f"SELECT day FROM ({MARKS}) m WHERE employee_id = %(one)s ORDER BY day", period).fetchone()
        if marked:
            raise HTTPException(409, f"{marked['day']:%d-%m-%Y} is marked already. Take that mark away first.")
        for day in (asked["first"] + timedelta(days=n) for n in range((asked["last"] - asked["first"]).days + 1)):
            if day.weekday() != person["weekly_off"] and day not in taken:
                mark_attendance(Marks(day=day, marks=[
                    Mark(employee_id=person["id"], status="half_leave" if asked["half"] else "leave")]), caller)
    caller.db.execute("UPDATE leave_requests SET approved = %s, answered_by = %s, answered_at = now() WHERE id = %s",
                      (body.approved, caller.user_id, request_id))


# ---- Coming and going ----


class Clocking(BaseModel):
    id: UUID
    going: bool


@router.post("/api/me/clock", status_code=204)
def clock(body: Clocking, caller: SignedIn):
    """Only the time of the server counts. A manager still marks the day."""
    with every_store(caller):
        me = myself(caller)
        if me["left_on"] and me["left_on"] < today():
            raise HTTPException(409, "You do not work here any more")
        caller.db.execute("INSERT INTO clockings (id, business_id, employee_id, going) VALUES (%s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
                          (body.id, caller.business_id, me["id"], body.going))


# ---- Papers that end, and things of the shop ----


class Thing(BaseModel):
    id: UUID
    kind: Literal["paper", "thing"]
    name: Name
    number: Annotated[Note, Field(max_length=60)] = ""
    until: date | None = None


class Back(BaseModel):
    back_on: date | None


@router.get("/api/employees/{employee_id}/things")
def things(employee_id: UUID, caller: Annotated[Caller, needs("staff.employees.view")]):
    return caller.db.execute(
        "SELECT id, kind, name, number, until, back_on FROM staff_things WHERE employee_id = %s ORDER BY kind, name, id", (employee_id,)).fetchall()


@router.post("/api/employees/{employee_id}/things", status_code=204)
def add_thing(employee_id: UUID, body: Thing, caller: EditPeople):
    find_employee(caller, employee_id)
    caller.db.execute(
        "INSERT INTO staff_things (id, business_id, employee_id, kind, name, number, until) VALUES (%s, %s, %s, %s, %s, %s, %s) "
        "ON CONFLICT (id) DO NOTHING", (body.id, caller.business_id, employee_id, body.kind, body.name, body.number, body.until))


@router.patch("/api/staff-things/{thing_id}", status_code=204)
def thing_back(thing_id: UUID, body: Back, caller: EditPeople):
    if not caller.db.execute("UPDATE staff_things SET back_on = %s WHERE id = %s", (body.back_on, thing_id)).rowcount:
        raise HTTPException(404, "Not found")


@router.delete("/api/staff-things/{thing_id}", status_code=204)
def drop_thing(thing_id: UUID, caller: EditPeople):
    if not caller.db.execute("DELETE FROM staff_things WHERE id = %s", (thing_id,)).rowcount:
        raise HTTPException(404, "Not found")


# ---- When someone leaves ----

GRATUITY_YEARS = 5
GRATUITY_MOST = 20_00_000 * RUPEE


def years_for_gratuity(joined: date, left_on: date) -> int:
    """Whole years, and one more when over six months are left. None under five years."""
    end, months = left_on + timedelta(days=1), 0
    months = (end.year - joined.year) * 12 + end.month - joined.month - (end.day < joined.day)
    if months < GRATUITY_YEARS * 12:
        return 0
    over = months % 12 > 6 or (months % 12 == 6 and end.day != joined.day)
    return months // 12 + over


@router.get("/api/employees/{employee_id}/leaving")
def leaving(employee_id: UUID, caller: SeeSalaries):
    """What the last payslip may add. Only a proposal: contracts and the state's rules differ."""
    person = find_employee(caller, employee_id)
    if not person["left_on"]:
        raise HTTPException(409, "Enter their last day of work first")
    terms = caller.db.execute(
        "SELECT pay_type, amount, coalesce(basic, amount) AS basic FROM pay_terms WHERE employee_id = %s AND starts <= %s "
        "ORDER BY starts DESC, seq DESC LIMIT 1", (employee_id, person["left_on"])).fetchone()
    if not terms:
        raise HTTPException(409, "Set the salary first")
    days = 26 if terms["pay_type"] == "monthly" else 1  # A month's wage is for 26 days of work.
    halves = max(leave_left(caller, person["left_on"], employee_id)[employee_id], 0)
    years = years_for_gratuity(person["joined"], person["left_on"])
    noted = caller.db.execute(
        "SELECT note, amount FROM staff_extras WHERE employee_id = %s AND kind = 'leaving' ORDER BY note", (employee_id,)).fetchall()
    return {
        "left_on": person["left_on"], "leave_left": halves, "leave_pay": to_rupee(terms["amount"] * halves, 2 * days),
        "years": years, "gratuity": min(to_rupee(terms["basic"] * 15 * years, days), GRATUITY_MOST),
        "advance": staff_balances(caller, "advance").get(employee_id, 0), "noted": noted,
        "things": [row["name"] for row in caller.db.execute(
            "SELECT name FROM staff_things WHERE employee_id = %s AND kind = 'thing' AND back_on IS NULL ORDER BY name", (employee_id,))],
    }


@router.get("/api/employees/{employee_id}/arrears")
def arrears(employee_id: UUID, since: date, caller: SeeSalaries):
    """What a raise adds to months whose payslips are made already, less what was added for it before."""
    find_employee(caller, employee_id)
    owed = 0
    for slip in caller.db.execute(SLIP + "AND p.employee_id = %s AND p.month >= %s", (employee_id, since.replace(day=1))).fetchall():
        run = Run(caller, slip["month"], employee_id)
        for person in run.people:
            now = run.figures(person)
            owed += now["salary"] + now["overtime"] - slip["salary"] - slip["overtime"]
    given = caller.db.execute(
        "SELECT coalesce(sum(amount), 0)::bigint AS n FROM staff_extras WHERE employee_id = %s AND kind = 'arrears' AND day >= %s",
        (employee_id, month_days(f"{since:%Y-%m}")[0])).fetchone()["n"]
    return {"arrears": max(owed - given, 0)}
