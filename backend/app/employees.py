"""People the shop pays: who they are, when they work and what they earn."""

from datetime import date, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from psycopg.errors import CheckViolation, UniqueViolation
from pydantic import BaseModel, Field, StringConstraints, model_validator

from app.core import Caller, between, every_store, lock, needs, today, update
from app.fields import Name, Note, Paise, Phone
from app.staff import refuse_other_store

router = APIRouter()

EditPeople = Annotated[Caller, needs("staff.employees.edit")]
EditMarks = Annotated[Caller, needs("staff.attendance.edit")]
EditPay = Annotated[Caller, needs("staff.salaries.edit")]

Title = Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)]
WeekDay = Annotated[int, Field(ge=0, le=6)]
LeaveDays = Annotated[int, Field(ge=0, le=366)]
DeviceNumber = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9]{0,20}$")]  # on the fingerprint device
Month = Annotated[str, StringConstraints(pattern=r"^20[0-9]{2}-(0[1-9]|1[0-2])$")]


def month_days(month: str) -> tuple[date, date]:
    first = date.fromisoformat(f"{month}-01")
    return first, (first + timedelta(days=31)).replace(day=1) - timedelta(days=1)


def find_employee(caller: Caller, employee_id: UUID) -> dict:
    """The employee, held until this request ends so that nobody else changes their pay."""
    lock(caller, f"staff:{employee_id}")
    found = caller.db.execute("SELECT * FROM employees WHERE id = %s", (employee_id,)).fetchone()
    if not found:
        raise HTTPException(404, "No such employee")
    return found


# ---- The list ----

SAME_NUMBER = "Someone else already has this number on the fingerprint device"


class NewEmployee(BaseModel):
    id: UUID
    name: Name
    store_id: UUID
    joined: date
    phone: Phone = ""
    title: Title = ""
    weekly_off: WeekDay | None = None
    leave_days: LeaveDays = 0
    leave_carry: LeaveDays = 0
    leave_brought: LeaveDays = 0
    off_work: Literal["nothing", "pay", "leave"] = "nothing"
    device_number: DeviceNumber = ""


class EmployeeEdit(BaseModel):
    name: Name = None
    store_id: UUID = None
    joined: date = None
    left_on: date | None = None
    phone: Phone = None
    title: Title = None
    weekly_off: WeekDay | None = None
    leave_days: LeaveDays = None
    leave_carry: LeaveDays = None
    leave_brought: LeaveDays = None
    off_work: Literal["nothing", "pay", "leave"] = None
    device_number: DeviceNumber = None


@router.get("/api/employees")
def employees(caller: Annotated[Caller, needs(
    "staff.employees.view", "staff.attendance.view", "staff.advances.view", "staff.salaries.view",
)]):
    return caller.db.execute(
        "SELECT e.id, e.name, e.phone, e.title, e.joined, e.left_on, e.weekly_off, e.leave_days, e.device_number, "
        "       e.store_id, s.name AS store "
        "FROM employees e JOIN stores s ON s.id = e.store_id "
        "ORDER BY e.left_on IS NOT NULL, e.name, e.id"
    ).fetchall()


@router.post("/api/employees", status_code=204)
def add_employee(body: NewEmployee, caller: EditPeople):
    lock(caller, body.id)
    if caller.db.execute("SELECT 1 FROM employees WHERE id = %s", (body.id,)).fetchone():
        return
    refuse_other_store(caller, body.store_id)
    values = {"business_id": caller.business_id, **body.model_dump()}
    try:
        caller.db.execute(
            f"INSERT INTO employees ({', '.join(values)}) VALUES ({', '.join(['%s'] * len(values))})",
            list(values.values()),
        )
    except UniqueViolation:
        raise HTTPException(409, SAME_NUMBER) from None


@router.patch("/api/employees/{employee_id}", status_code=204)
def edit_employee(employee_id: UUID, body: EmployeeEdit, caller: EditPeople):
    person = find_employee(caller, employee_id)
    if body.store_id:
        refuse_other_store(caller, body.store_id)
    refuse_paid_days(caller, person, body)
    try:
        update(caller, "employees", employee_id, body)
    except CheckViolation:
        raise HTTPException(422, "The last day cannot be before the first day") from None
    except UniqueViolation:
        raise HTTPException(409, SAME_NUMBER) from None
    close_logins(caller)


def refuse_paid_days(caller: Caller, person: dict, body: EmployeeEdit) -> None:
    """The days that a payslip counts cannot stop or start being days of work."""
    never, one, changed = date(9999, 1, 1), timedelta(days=1), []
    if "left_on" in body.model_fields_set and body.left_on != person["left_on"]:
        old, new = sorted((person["left_on"] or never, body.left_on or never))
        changed.append((old + one, new))
    if body.joined and body.joined != person["joined"]:
        old, new = sorted((person["joined"], body.joined))
        changed.append((old, new - one))
    for start, end in changed:
        if made := caller.db.execute(
            "SELECT p.month FROM payslips p WHERE p.employee_id = %s AND p.month BETWEEN %s AND %s "
            "AND NOT EXISTS (SELECT FROM payslip_cancels c WHERE c.payslip_id = p.id) ORDER BY p.month LIMIT 1",
            (person["id"], start.replace(day=1), end)).fetchone():
            raise HTTPException(409, f"The payslip for {made['month']:%m-%Y} counts these days. Cancel it first.")


def close_logins(caller: Caller) -> int:
    """Whoever does not work here any more cannot sign in, and is no longer chosen as salesperson.
    The jobs run this every day. An owner's login is left alone."""
    done = 0
    with every_store(caller):
        for table, key, more in (("users", "user_id", " AND t.role_id NOT IN (SELECT id FROM roles WHERE is_owner)"),
                                 ("salespeople", "salesperson_id", "")):
            done += caller.db.execute(
                f"UPDATE {table} t SET active = false FROM employees e WHERE e.{key} = t.id AND t.active "
                f"AND e.left_on < %s{more}", (today(),)).rowcount
    return done


# ---- Attendance ----

Status = Literal["present", "half", "half_leave", "absent", "leave", "off"]
HERE = ("present", "half", "half_leave")

# The mark that counts for each day.
MARKS = (
    "SELECT * FROM (SELECT DISTINCT ON (employee_id, day) employee_id, day, status, overtime, late, user_id "
    "  FROM attendance WHERE day BETWEEN %(first)s AND %(last)s "
    "  ORDER BY employee_id, day, seq DESC) a WHERE status IS NOT NULL"
)


class Mark(BaseModel):
    employee_id: UUID
    status: Status | None  # None takes the mark away.
    overtime: Annotated[int, Field(ge=0, le=1440)] = 0
    late: Annotated[int, Field(ge=0, le=1440)] = 0  # minutes


class Marks(BaseModel):
    day: date
    marks: Annotated[list[Mark], Field(min_length=1, max_length=500)]


def leave_left(caller: Caller, on: date, employee_id: UUID | None = None) -> dict[UUID, int]:
    """Half days of paid leave left at the end of the year of this day. A year gives its share for the
    time they work here, and what is unused goes on into the next one, up to a limit.

    shortcut: today's settings count for the past as well, keep them by date when shops change them often"""
    people = caller.db.execute(
        "SELECT * FROM employees WHERE %(one)s::uuid IS NULL OR id = %(one)s", {"one": employee_id}).fetchall()
    if not people:
        return {}
    start, end = date(min(one["leave_from"] for one in people), 1, 1), date(on.year, 12, 31)
    closed: dict[UUID | None, set[date]] = {}
    for row in caller.db.execute("SELECT store_id, day FROM holidays WHERE day BETWEEN %s AND %s", (start, end)):
        closed.setdefault(row["store_id"], set()).add(row["day"])
    marks: dict[UUID, list] = {}
    for row in caller.db.execute(
        MARKS + " AND status IN ('present', 'half', 'leave', 'half_leave')", {"first": start, "last": end}):
        marks.setdefault(row["employee_id"], []).append(row)
    found = {}
    for one in people:
        shut, change = closed.get(None, set()) | closed.get(one["store_id"], set()), {}
        for mark in marks.get(one["id"], []):
            day, status = mark["day"], mark["status"]
            halves = {"leave": -2, "half_leave": -1}.get(status, 0)
            if one["off_work"] == "leave" and not halves and (day.weekday() == one["weekly_off"] or day in shut):
                halves = 2 if status == "present" else 1
            change[day.year] = change.get(day.year, 0) + halves
        left = 2 * one["leave_brought"]
        for year in range(one["leave_from"], on.year + 1):
            first, last = date(year, 1, 1), date(year, 12, 31)
            here = (min(one["left_on"] or last, last) - max(one["joined"], first)).days + 1
            left += 2 * one["leave_days"] * max(here, 0) // ((last - first).days + 1) + change.get(year, 0)
            if year < on.year:
                left = max(0, min(left, 2 * one["leave_carry"]))
        found[one["id"]] = left
    return found


@router.get("/api/attendance")
def attendance(month: Month, caller: Annotated[Caller, needs("staff.attendance.view")]):
    first, last = month_days(month)
    period = {"first": first, "last": last, "year": first.replace(month=1, day=1),
              "end": first.replace(month=12, day=31)}
    left = leave_left(caller, last)
    return {
        "employees": [{**row, "leave_left": left[row["id"]]} for row in caller.db.execute(
            "SELECT e.id, e.name, e.title, e.joined, e.left_on, e.weekly_off, e.leave_days, s.name AS store, "
            "  EXISTS (SELECT FROM payslips p WHERE p.employee_id = e.id AND p.month = %(first)s "
            "    AND NOT EXISTS (SELECT FROM payslip_cancels c WHERE c.payslip_id = p.id)) AS closed, "
            f"  (SELECT sum(CASE status WHEN 'leave' THEN 2 ELSE 1 END) / 2.0 FROM ({MARKS.replace('%(first)s', '%(year)s').replace('%(last)s', '%(end)s')}"
            "     AND status IN ('leave', 'half_leave')) l WHERE l.employee_id = e.id)::float AS leave_used "
            "FROM employees e JOIN stores s ON s.id = e.store_id "
            "WHERE e.joined <= %(last)s AND (e.left_on IS NULL OR e.left_on >= %(first)s) "
            "ORDER BY e.name, e.id", period)],
        "clock": caller.db.execute(
            "SELECT employee_id, (at AT TIME ZONE 'Asia/Kolkata')::date AS day, min(at) FILTER (WHERE NOT going) AS came, "
            "  max(at) FILTER (WHERE going) AS went FROM clockings WHERE at >= %s AND at < %s GROUP BY 1, 2",
            between(first, last)).fetchall(),
        "marks": caller.db.execute(
            "SELECT m.employee_id, m.day, m.status, m.overtime, m.late, u.name AS by "
            f"FROM ({MARKS}) m JOIN users u ON u.id = m.user_id ORDER BY m.day, m.employee_id", period,
        ).fetchall(),
    }


@router.post("/api/attendance", status_code=204)
def mark_attendance(body: Marks, caller: EditMarks):
    # Always in the same order, so two people marking the same day cannot block each other.
    for mark in sorted(body.marks, key=lambda one: one.employee_id):
        person = find_employee(caller, mark.employee_id)
        if body.day < person["joined"] or (person["left_on"] and body.day > person["left_on"]):
            raise HTTPException(422, f"{person['name']} did not work here on this day")
        if body.day > today() and mark.status not in (None, "leave", "half_leave", "off"):
            raise HTTPException(422, "Only leave and days off can be marked ahead")
        if caller.db.execute(
            "SELECT 1 FROM payslips p WHERE employee_id = %s AND month = %s "
            "AND NOT EXISTS (SELECT FROM payslip_cancels c WHERE c.payslip_id = p.id)",
            (mark.employee_id, body.day.replace(day=1)),
        ).fetchone():
            raise HTTPException(409, f"{person['name']}'s salary for this month is already made")
        caller.db.execute(
            "INSERT INTO attendance (business_id, employee_id, day, status, overtime, late, user_id) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (caller.business_id, mark.employee_id, body.day, mark.status,
             mark.overtime if mark.status in (*HERE, "off") else 0, mark.late if mark.status in HERE else 0, caller.user_id),
        )


# ---- Days on which the shop is closed ----


class Holiday(BaseModel):
    id: UUID
    day: date
    name: Name
    store_id: UUID | None = None


@router.get("/api/holidays")
def holidays(caller: Annotated[Caller, needs("staff.attendance.view")]):
    return caller.db.execute(
        "SELECT h.id, h.day, h.name, h.store_id, coalesce(s.name, '') AS store FROM holidays h LEFT JOIN stores s ON s.id = h.store_id "
        "WHERE h.day > current_date - 400 ORDER BY h.day").fetchall()


def refuse_made(caller: Caller, day: date) -> None:
    if caller.db.execute(
        "SELECT 1 FROM payslips p WHERE p.month = %s AND NOT EXISTS (SELECT FROM payslip_cancels c WHERE c.payslip_id = p.id)",
        (day.replace(day=1),)).fetchone():
        raise HTTPException(409, "Payslips for this month are made already. Cancel them first.")


@router.post("/api/holidays", status_code=204)
def add_holiday(body: Holiday, caller: EditMarks):
    """Staff who are not marked on that day are paid, and it takes none of their leave."""
    if caller.home and body.store_id != caller.home:
        raise HTTPException(403, "You can only do this for your own store")
    refuse_made(caller, body.day)
    try:
        caller.db.execute(
            "INSERT INTO holidays (id, business_id, store_id, day, name) VALUES (%s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
            (body.id, caller.business_id, body.store_id, body.day, body.name))
    except UniqueViolation:
        raise HTTPException(409, "This day is a holiday already") from None


@router.delete("/api/holidays/{holiday_id}", status_code=204)
def drop_holiday(holiday_id: UUID, caller: EditMarks):
    found = caller.db.execute("SELECT day, store_id FROM holidays WHERE id = %s", (holiday_id,)).fetchone()
    if not found or (caller.home and found["store_id"] != caller.home):
        raise HTTPException(404, "Not found")
    refuse_made(caller, found["day"])
    caller.db.execute("DELETE FROM holidays WHERE id = %s", (holiday_id,))


# ---- What they earn ----


class PayTerms(BaseModel):
    id: UUID
    starts: date
    pay_type: Literal["monthly", "daily"]
    amount: Annotated[Paise, Field(gt=0)]
    basic: Paise | None = None
    overtime_rate: Paise = 0
    pf: bool = False
    esi: bool = False
    ptax: Paise = 0
    ptax_feb: Paise | None = None  # Some states take more in February.
    tds: Paise = 0
    pay_to: Note = ""
    # Whoever has this login sees these payslips, so only someone who sees salaries sets it.
    user_id: UUID | None = None
    salesperson_id: UUID | None = None

    @model_validator(mode="after")
    def basic_is_a_part(self):
        if self.basic is not None and self.basic > self.amount:
            raise ValueError("the basic pay cannot be more than the salary")
        return self


@router.get("/api/employees/{employee_id}/pay")
def pay_details(employee_id: UUID, caller: Annotated[Caller, needs("staff.salaries.view")]):
    person = find_employee(caller, employee_id)
    choose = caller.can("staff.salaries.edit")  # Only they need the lists to choose from.
    return {
        "user_id": person["user_id"], "salesperson_id": person["salesperson_id"],
        "uan": person["uan"], "esi_number": person["esi_number"], "pan": person["pan"],
        "terms": caller.db.execute(
            "SELECT * FROM (SELECT DISTINCT ON (t.starts) t.id, t.starts, t.pay_type, t.amount, t.basic, "
            "  t.overtime_rate, t.pf, t.esi, t.ptax, t.ptax_feb, t.tds, t.pay_to, t.at, u.name AS by "
            "FROM pay_terms t JOIN users u ON u.id = t.user_id WHERE t.employee_id = %s "
            "ORDER BY t.starts, t.seq DESC) latest ORDER BY starts DESC", (employee_id,),
        ).fetchall(),
        "users": caller.db.execute(
            "SELECT id, name, username FROM users WHERE active OR id = %s ORDER BY name", (person["user_id"],)
        ).fetchall() if choose else [],
        "salespeople": caller.db.execute(
            "SELECT id, name FROM salespeople WHERE active OR id = %s ORDER BY name", (person["salesperson_id"],)
        ).fetchall() if choose else [],
    }


class Numbers(BaseModel):
    """For the returns to the PF, ESI and income tax offices."""

    uan: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^([0-9]{12})?$")] = None
    esi_number: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^([0-9]{10})?$")] = None
    pan: Annotated[str, StringConstraints(strip_whitespace=True, to_upper=True, pattern=r"^([A-Za-z]{5}[0-9]{4}[A-Za-z])?$")] = None


@router.patch("/api/employees/{employee_id}/numbers", status_code=204)
def set_numbers(employee_id: UUID, body: Numbers, caller: EditPay):
    find_employee(caller, employee_id)
    update(caller, "employees", employee_id, body)


@router.post("/api/employees/{employee_id}/pay", status_code=204)
def set_pay(employee_id: UUID, body: PayTerms, caller: EditPay):
    person = find_employee(caller, employee_id)
    if body.starts < person["joined"]:
        raise HTTPException(422, "The salary cannot start before they joined")
    for table, chosen in (("users", body.user_id), ("salespeople", body.salesperson_id)):
        if chosen and not caller.db.execute(f"SELECT 1 FROM {table} WHERE id = %s", (chosen,)).fetchone():
            raise HTTPException(404, "Not found")
    links = {"user_id": body.user_id, "salesperson_id": body.salesperson_id}
    if links != {key: person[key] for key in links}:
        try:
            caller.db.execute(
                "UPDATE employees SET user_id = %s, salesperson_id = %s WHERE id = %s",
                (*links.values(), employee_id),
            )
        except UniqueViolation:
            raise HTTPException(409, "This login or salesperson already belongs to another employee") from None
    values = {"business_id": caller.business_id, "employee_id": employee_id, "by": caller.user_id,
              **body.model_dump(exclude=set(links))}
    values["user_id"] = values.pop("by")
    caller.db.execute(
        f"INSERT INTO pay_terms ({', '.join(values)}) VALUES ({', '.join(['%s'] * len(values))}) "
        "ON CONFLICT (id) DO NOTHING", list(values.values()),
    )
