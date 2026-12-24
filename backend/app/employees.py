"""People the shop pays: who they are, when they work and what they earn."""

from datetime import date, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from psycopg.errors import CheckViolation, UniqueViolation
from pydantic import BaseModel, Field, StringConstraints, model_validator

from app.core import Caller, lock, needs, today, update
from app.fields import Name, Note, Paise, Phone
from app.staff import refuse_other_store

router = APIRouter()

EditPeople = Annotated[Caller, needs("staff.employees.edit")]
EditMarks = Annotated[Caller, needs("staff.attendance.edit")]
EditPay = Annotated[Caller, needs("staff.salaries.edit")]

Title = Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)]
WeekDay = Annotated[int, Field(ge=0, le=6)]
LeaveDays = Annotated[int, Field(ge=0, le=366)]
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


class NewEmployee(BaseModel):
    id: UUID
    name: Name
    store_id: UUID
    joined: date
    phone: Phone = ""
    title: Title = ""
    weekly_off: WeekDay | None = None
    leave_days: LeaveDays = 0


class EmployeeEdit(BaseModel):
    name: Name = None
    store_id: UUID = None
    joined: date = None
    left_on: date | None = None
    phone: Phone = None
    title: Title = None
    weekly_off: WeekDay | None = None
    leave_days: LeaveDays = None


@router.get("/api/employees")
def employees(caller: Annotated[Caller, needs(
    "staff.employees.view", "staff.attendance.view", "staff.advances.view", "staff.salaries.view",
)]):
    return caller.db.execute(
        "SELECT e.id, e.name, e.phone, e.title, e.joined, e.left_on, e.weekly_off, e.leave_days, "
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
    caller.db.execute(
        f"INSERT INTO employees ({', '.join(values)}) VALUES ({', '.join(['%s'] * len(values))})",
        list(values.values()),
    )


@router.patch("/api/employees/{employee_id}", status_code=204)
def edit_employee(employee_id: UUID, body: EmployeeEdit, caller: EditPeople):
    find_employee(caller, employee_id)
    if body.store_id:
        refuse_other_store(caller, body.store_id)
    try:
        update(caller, "employees", employee_id, body)
    except CheckViolation:
        raise HTTPException(422, "The last day cannot be before the first day") from None


# ---- Attendance ----

Status = Literal["present", "half", "absent", "leave", "off"]

# The mark that counts for each day.
MARKS = (
    "SELECT * FROM (SELECT DISTINCT ON (employee_id, day) employee_id, day, status, overtime, user_id "
    "  FROM attendance WHERE day BETWEEN %(first)s AND %(last)s "
    "  ORDER BY employee_id, day, seq DESC) a WHERE status IS NOT NULL"
)


class Mark(BaseModel):
    employee_id: UUID
    status: Status | None  # None takes the mark away.
    overtime: Annotated[int, Field(ge=0, le=1440)] = 0


class Marks(BaseModel):
    day: date
    marks: Annotated[list[Mark], Field(min_length=1, max_length=500)]


@router.get("/api/attendance")
def attendance(month: Month, caller: Annotated[Caller, needs("staff.attendance.view")]):
    first, last = month_days(month)
    period = {"first": first, "last": last, "year": first.replace(month=1, day=1),
              "end": first.replace(month=12, day=31)}
    return {
        "employees": caller.db.execute(
            "SELECT e.id, e.name, e.title, e.joined, e.left_on, e.weekly_off, e.leave_days, s.name AS store, "
            "  EXISTS (SELECT FROM payslips p WHERE p.employee_id = e.id AND p.month = %(first)s "
            "    AND NOT EXISTS (SELECT FROM payslip_cancels c WHERE c.payslip_id = p.id)) AS closed, "
            f"  (SELECT count(*) FROM ({MARKS.replace('%(first)s', '%(year)s').replace('%(last)s', '%(end)s')}"
            "     AND status = 'leave') l WHERE l.employee_id = e.id) AS leave_used "
            "FROM employees e JOIN stores s ON s.id = e.store_id "
            "WHERE e.joined <= %(last)s AND (e.left_on IS NULL OR e.left_on >= %(first)s) "
            "ORDER BY e.name, e.id", period,
        ).fetchall(),
        "marks": caller.db.execute(
            "SELECT m.employee_id, m.day, m.status, m.overtime, u.name AS by "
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
        if body.day > today() and mark.status not in (None, "leave", "off"):
            raise HTTPException(422, "Only leave and days off can be marked ahead")
        if caller.db.execute(
            "SELECT 1 FROM payslips p WHERE employee_id = %s AND month = %s "
            "AND NOT EXISTS (SELECT FROM payslip_cancels c WHERE c.payslip_id = p.id)",
            (mark.employee_id, body.day.replace(day=1)),
        ).fetchone():
            raise HTTPException(409, f"{person['name']}'s salary for this month is already made")
        caller.db.execute(
            "INSERT INTO attendance (business_id, employee_id, day, status, overtime, user_id) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (caller.business_id, mark.employee_id, body.day, mark.status,
             mark.overtime if mark.status in ("present", "half", "off") else 0, caller.user_id),
        )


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
            "  t.overtime_rate, t.pf, t.esi, t.ptax, t.tds, t.pay_to, t.at, u.name AS by "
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
