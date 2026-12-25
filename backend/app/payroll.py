"""Advances, payslips and salary payments.

A payslip is worked out from attendance, pay, commission and advances. It is never
edited: cancelling it puts everything back, and then a new one can be made.
"""

from dataclasses import dataclass, field, fields, replace
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID, uuid5

from fastapi import APIRouter, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from app.core import (
    IST,
    Caller,
    SignedIn,
    day_start,
    every_store,
    fingerprint,
    lock,
    needs,
    refuse_locked,
    today,
    update,
)
from app.documents import next_number
from app.employees import MARKS, Month, find_employee, leave_left, month_days
from app.fields import Note, Paise
from app.money import Method, another_bank, record, reverse_money
from app.salespeople import commissions

router = APIRouter()

SeeAdvances = Annotated[Caller, needs("staff.advances.view")]
EditAdvances = Annotated[Caller, needs("staff.advances.edit")]
SeeSalaries = Annotated[Caller, needs("staff.salaries.view")]
EditSalaries = Annotated[Caller, needs("staff.salaries.edit")]

# ---- The sums ----

RUPEE = 100
# The rules since the PF ceiling went from 15,000 to 25,000 rupees on 17 September 2026.
# Older months had other rules, so no payslips are made for them.
FIRST_MONTH = date(2026, 10, 1)
PF_CEILING = 25_000_00
PF_BP = 1200  # From the employee, and the same again from the shop.
ESI_BP, EMPLOYER_ESI_BP = 75, 325
ESI_FREE_DAY = 176_00  # Up to this much a day, only the shop pays ESI.

# Halves of a day that are paid. Someone with a monthly salary is paid unless marked absent.
PAID = {
    "monthly": {"present": 2, "half": 1, "absent": 0, "leave": 2, "off": 2, "unmarked": 2, "holiday": 2, "half_leave": 2},
    "daily": {"present": 2, "half": 1, "absent": 0, "leave": 2, "off": 0, "unmarked": 0, "holiday": 2, "half_leave": 2},
}


@dataclass
class Terms:
    starts: date
    pay_type: str
    amount: int
    basic: int | None
    overtime_rate: int
    pf: bool
    esi: bool
    ptax: int
    pay_to: str = ""
    tds: int = 0  # income tax
    ptax_feb: int | None = None


@dataclass
class Worked:
    salary: int = 0
    basic: int = 0  # the part of the salary that is basic pay
    overtime: int = 0
    half_days: int = 0
    overtime_minutes: int = 0
    no_terms: int = 0  # days before any salary was set
    extra_halves: int = 0  # paid on top for work on days off
    late: int = 0
    late_halves: int = 0
    days: dict[str, int] = field(default_factory=lambda: dict.fromkeys(PAID["monthly"], 0))


def to_rupee(top: int, bottom: int = 1) -> int:
    """The nearest whole rupee of top / bottom paise."""
    return (2 * top + bottom * RUPEE) // (2 * bottom * RUPEE) * RUPEE


def up_to_rupee(top: int, bottom: int) -> int:
    return -(-top // (bottom * RUPEE)) * RUPEE


def worked(
    first: date, joined: date, left_on: date | None, weekly_off: int | None,
    terms: list[Terms], marks: dict[date, tuple], holidays: frozenset[date] = frozenset(),
    pay_off_work: bool = False, late_marks: int | None = None,
) -> Worked:
    """What someone earned with their time in the month that starts on this day. The terms
    are in the order in which they start."""
    last = (first + timedelta(days=31)).replace(day=1) - timedelta(days=1)
    found, salary, basic, overtime = Worked(), 0, 0, 0
    # Added up in half days, and for monthly pay in shares of the month, so that
    # nothing is rounded before the end.
    whole = 2 * last.day
    day, end = max(first, joined), min(last, left_on or last)
    while day <= end:
        usual = "off" if day.weekday() == weekly_off else "holiday" if day in holidays else "unmarked"
        status, minutes, *late = marks.get(day, (usual, 0))
        found.late += any(late)
        found.days[status] += 1
        now = next((one for one in reversed(terms) if one.starts <= day), None)
        if now:
            halves, more = PAID[now.pay_type][status], 0
            if usual != "unmarked" and status in ("present", "half"):
                free = PAID[now.pay_type][usual]  # what the day off pays by itself
                if pay_off_work:
                    more = free
                else:
                    halves = max(halves, free)
            found.extra_halves += more
            share = (halves + more) * (1 if now.pay_type == "monthly" else last.day)
            salary += now.amount * share
            basic += (now.amount if now.basic is None else now.basic) * share
            overtime += now.overtime_rate * minutes
            found.half_days += halves
            found.overtime_minutes += minutes
        else:
            found.no_terms += 1
        day += timedelta(days=1)
    if late_marks and terms:
        found.late_halves, now = found.late // late_marks, terms[-1]
        share = found.late_halves * (1 if now.pay_type == "monthly" else last.day)
        salary = max(salary - now.amount * share, 0)
        basic = max(basic - (now.amount if now.basic is None else now.basic) * share, 0)
    found.salary, found.basic = to_rupee(salary, whole), to_rupee(basic, whole)
    found.overtime = to_rupee(overtime, 60)
    return found


def taken_off(terms: Terms, time: Worked, total: int) -> dict[str, int]:
    """PF, ESI and professional tax on everything earned in a month.

    In the labour codes of 2025 wages are the basic pay, but at least half of the total.
    """
    wages = max(time.basic, (total + 1) // 2)
    pf = to_rupee(min(wages, PF_CEILING) * PF_BP, 10000) if terms.pf else 0
    free = 2 * wages <= ESI_FREE_DAY * time.half_days
    return {
        "pf": pf,
        "employer_pf": pf,
        "esi": up_to_rupee(wages * ESI_BP, 10000) if terms.esi and not free else 0,
        "employer_esi": up_to_rupee(wages * EMPLOYER_ESI_BP, 10000) if terms.esi else 0,
        "ptax": terms.ptax if total > 0 else 0,
        "tds": terms.tds if total > 0 else 0,
        "wages": wages,
    }


# ---- Balances ----


def staff_balances(caller: Caller, account: str) -> dict[UUID, int]:
    """For 'advance' what each person owes the shop, for 'salary' what the shop owes them."""
    return {row["employee_id"]: row["amount"] for row in caller.db.execute(
        "SELECT employee_id, sum(amount)::bigint AS amount FROM staff_entries WHERE account = %s "
        "GROUP BY employee_id", (account,))}


def add_entry(caller: Caller, employee_id: UUID, account: str, kind: str, amount: int, **more) -> None:
    values = {"business_id": caller.business_id, "user_id": caller.user_id, "employee_id": employee_id,
              "account": account, "kind": kind, "amount": amount, **more}
    caller.db.execute(
        f"INSERT INTO staff_entries ({', '.join(values)}) VALUES ({', '.join(['%s'] * len(values))})",
        list(values.values()),
    )


def seen_before(caller: Caller, entry_id: UUID, employee_id: UUID, kind: str, amount: int) -> bool:
    old = caller.db.execute(
        "SELECT employee_id, kind, amount FROM staff_entries WHERE id = %s", (entry_id,)
    ).fetchone()
    if old and old != {"employee_id": employee_id, "kind": kind, "amount": amount}:
        raise HTTPException(409, "Something different was already saved with this ID")
    return bool(old)


def cancel_entry(caller: Caller, entry_id: UUID, account: str, too_late: str) -> None:
    """Take back a payment, unless a later one depends on it."""
    entry = caller.db.execute(
        "SELECT employee_id FROM staff_entries WHERE id = %s AND account = %s "
        "AND payslip_id IS NULL AND reverses IS NULL", (entry_id, account),
    ).fetchone()
    if not entry:
        raise HTTPException(404, "Not found")
    find_employee(caller, entry["employee_id"])
    entry = caller.db.execute(
        "SELECT e.*, EXISTS (SELECT FROM staff_entries r WHERE r.reverses = e.id) AS cancelled "
        "FROM staff_entries e WHERE id = %s", (entry_id,),
    ).fetchone()
    if entry["cancelled"]:
        return
    if staff_balances(caller, account)[entry["employee_id"]] - entry["amount"] < 0:
        raise HTTPException(409, too_late)
    if entry["kind"] != "opening":
        money = caller.db.execute("SELECT * FROM money_entries WHERE id = %s", (entry_id,)).fetchone()
        if not money:
            raise HTTPException(409, "Another store paid this. Choose that store at the top of the menu first.")
        reverse_money(caller, money)
    add_entry(caller, entry["employee_id"], account, entry["kind"], -entry["amount"], reverses=entry_id)


# ---- Advances ----


class Advance(BaseModel):
    id: UUID
    employee_id: UUID
    kind: Literal["given", "repaid", "opening"]  # opening: from before this software
    method: Method | None = None
    amount: Annotated[Paise, Field(gt=0)]
    note: Note = ""


class AdvanceCut(BaseModel):
    advance_cut: Paise | None


@router.get("/api/staff-advances")
def advances(caller: SeeAdvances):
    balances = staff_balances(caller, "advance")
    return [
        {**row, "balance": balances.get(row["id"], 0)} for row in caller.db.execute(
            "SELECT e.id, e.name, e.title, e.left_on, e.advance_cut, s.name AS store "
            "FROM employees e JOIN stores s ON s.id = e.store_id ORDER BY e.name, e.id")
        if not row["left_on"] or row["left_on"] >= today() or balances.get(row["id"])
    ]


@router.get("/api/staff-advances/{employee_id}")
def advance_entries(employee_id: UUID, caller: SeeAdvances):
    return entries_of(caller, employee_id, "advance")


def entries_of(caller: Caller, employee_id: UUID, account: str) -> list[dict]:
    return caller.db.execute(
        "SELECT e.id, e.at, e.kind, e.amount, e.note, m.method, u.name AS by, to_char(p.month, 'YYYY-MM') AS month, "
        "  EXISTS (SELECT FROM staff_entries r WHERE r.reverses = e.id) AS cancelled "
        "FROM staff_entries e JOIN users u ON u.id = e.user_id LEFT JOIN money_entries m ON m.id = e.id "
        "LEFT JOIN payslips p ON p.id = e.payslip_id "
        "WHERE e.employee_id = %s AND e.account = %s AND e.reverses IS NULL ORDER BY e.seq DESC",
        (employee_id, account),
    ).fetchall()


@router.post("/api/staff-advances", status_code=204)
def add_advance(body: Advance, caller: EditAdvances):
    person = find_employee(caller, body.employee_id)
    amount = -body.amount if body.kind == "repaid" else body.amount
    if seen_before(caller, body.id, body.employee_id, body.kind, amount):
        return
    if (body.method is None) != (body.kind == "opening"):
        raise HTTPException(422, "Choose how it was paid")
    if staff_balances(caller, "advance").get(body.employee_id, 0) + amount < 0:
        raise HTTPException(409, f"{person['name']} does not owe this much")
    if body.method:
        record(caller, caller.store or person["store_id"], body.method, -amount, "staff_advance",
               id=body.id, note="Staff advance")
    add_entry(caller, body.employee_id, "advance", body.kind, amount, id=body.id, note=body.note)


@router.patch("/api/staff-advances/{employee_id}", status_code=204)
def set_advance_cut(employee_id: UUID, body: AdvanceCut, caller: EditAdvances):
    find_employee(caller, employee_id)
    update(caller, "employees", employee_id, body)


@router.post("/api/staff-advances/{entry_id}/cancel", status_code=204)
def cancel_advance(entry_id: UUID, caller: EditAdvances):
    cancel_entry(caller, entry_id, "advance", "Part of this advance was already paid back")


# ---- Payslips ----


class Slip(BaseModel):
    id: UUID
    employee_id: UUID
    bonus: Paise = 0
    deduction: Paise = 0
    recover: Paise | None = None  # of the advance; None for what was agreed
    note: Note = ""
    net: Annotated[int, Field(ge=0)]  # what the screen showed


class Slips(BaseModel):
    month: Month
    slips: Annotated[list[Slip], Field(min_length=1, max_length=500)]


class Preview(BaseModel):
    month: Month
    slip: Slip


SLIP = (
    "SELECT p.id, p.employee_id, p.number, to_char(p.month, 'YYYY-MM') AS month, p.pay_type, p.rate, p.days, "
    "  p.half_days, p.overtime_minutes, p.salary, p.overtime, p.commission, p.bonus, p.deduction, p.gross, "
    "  p.extra_halves, p.late, p.late_halves, p.pf, p.esi, p.ptax, p.tds, p.employer_pf, p.employer_esi, p.recovered, p.net, p.note, p.made_at, "
    "  e.name, e.title, e.joined, s.name AS store, s.address AS store_address, "
    "  coalesce((SELECT jsonb_agg(jsonb_build_object('note', x.note, 'amount', x.amount) ORDER BY x.day, x.id) FROM staff_extras x "
    "    WHERE x.employee_id = p.employee_id AND x.day >= p.month AND x.day < p.month + interval '1 month'), '[]') AS extras "
    "FROM payslips p JOIN employees e ON e.id = p.employee_id JOIN stores s ON s.id = e.store_id "
    "WHERE NOT EXISTS (SELECT FROM payslip_cancels c WHERE c.payslip_id = p.id) "
)


class Run:
    """Everything that decides the salaries of one month, read once for everyone."""

    def __init__(self, caller: Caller, month: str, employee_id: UUID | None = None):
        self.first, self.last = month_days(month)
        period = {"first": self.first, "last": self.last, "one": employee_id}
        self.people = caller.db.execute(
            "SELECT e.*, s.name AS store FROM employees e JOIN stores s ON s.id = e.store_id "
            "WHERE e.joined <= %(last)s AND (e.left_on IS NULL OR e.left_on >= %(first)s) "
            "AND (%(one)s::uuid IS NULL OR e.id = %(one)s) ORDER BY e.name, e.id", period,
        ).fetchall()
        self.terms: dict[UUID, list[Terms]] = {}
        names = [one.name for one in fields(Terms)]
        for row in caller.db.execute(
            f"SELECT DISTINCT ON (employee_id, starts) employee_id, {', '.join(names)} FROM pay_terms "
            "WHERE starts <= %(last)s ORDER BY employee_id, starts, seq DESC", period,
        ):
            self.terms.setdefault(row.pop("employee_id"), []).append(Terms(**row))
        self.marks: dict[UUID, dict] = {}
        for row in caller.db.execute(MARKS, period):
            self.marks.setdefault(row["employee_id"], {})[row["day"]] = (row["status"], row["overtime"], row["late"])
        self.late_marks = caller.db.execute("SELECT late_marks FROM businesses").fetchone()["late_marks"]
        # They may have sold in any store.
        with every_store(caller):
            self.commissions = {
                row["id"]: row["commission"] for row in commissions(caller, self.first, self.last)}
        self.holidays: dict[UUID | None, set[date]] = {}
        for row in caller.db.execute("SELECT store_id, day FROM holidays WHERE day BETWEEN %(first)s AND %(last)s", period):
            self.holidays.setdefault(row["store_id"], set()).add(row["day"])
        self.extras: dict[UUID, list] = {}  # written down during the month
        for row in caller.db.execute(
            "SELECT id, employee_id, day, amount, note, kind FROM staff_extras WHERE day BETWEEN %(first)s AND %(last)s ORDER BY day", period):
            self.extras.setdefault(row.pop("employee_id"), []).append(row)
        self.advances = staff_balances(caller, "advance")
        self.due = staff_balances(caller, "salary")

    def ends(self, person: dict) -> date:
        return min(self.last, person["left_on"] or self.last)

    def figures(self, person: dict, bonus: int = 0, deduction: int = 0, recover: int | None = None) -> dict:
        """One payslip. Its net is below nothing when too much is taken off."""
        terms = self.terms.get(person["id"], [])
        if terms and self.first.month == 2 and terms[-1].ptax_feb is not None:
            terms = [*terms[:-1], replace(terms[-1], ptax=terms[-1].ptax_feb)]
        time = worked(self.first, person["joined"], person["left_on"], person["weekly_off"], terms,
                      self.marks.get(person["id"], {}),
                      frozenset(self.holidays.get(None, set()) | self.holidays.get(person["store_id"], set())),
                      person["off_work"] == "pay", self.late_marks)
        leaving = sum(one["amount"] for one in self.extras.get(person["id"], []) if one["kind"] == "leaving")
        noted = [one["amount"] for one in self.extras.get(person["id"], [])]
        bonus += sum(one for one in noted if one > 0)
        deduction -= sum(one for one in noted if one < 0)
        # More goods came back than were sold: nothing is earned, and nothing is owed.
        commission = max(0, to_rupee(self.commissions.get(person["salesperson_id"], 0)))
        total = time.salary + time.overtime + commission + bonus
        gross = total - deduction
        off = taken_off(terms[-1], time, total - max(leaving, 0)) if terms else dict.fromkeys(
            ("pf", "employer_pf", "esi", "employer_esi", "ptax", "tds", "wages"), 0)
        left = gross - off["pf"] - off["esi"] - off["ptax"] - off["tds"]
        if recover is None:
            owed = self.advances.get(person["id"], 0)
            last = person["left_on"] and person["left_on"] <= self.last  # Nothing can be taken back later.
            agreed = owed if last or person["advance_cut"] is None else person["advance_cut"]
            recover = max(0, min(owed, agreed, left))
        return {
            "pay_type": terms[-1].pay_type if terms else None, "rate": terms[-1].amount if terms else None,
            "days": time.days, "half_days": time.half_days, "overtime_minutes": time.overtime_minutes,
            "salary": time.salary, "overtime": time.overtime, "commission": commission, "bonus": bonus,
            "deduction": deduction, "gross": gross, **off, "recovered": recover, "net": left - recover,
            "extra_halves": time.extra_halves, "late": time.late, "late_halves": time.late_halves, "no_terms": time.no_terms,
        }


@router.get("/api/salaries")
def salaries(month: Month, caller: SeeSalaries):
    """The payslips of a month. Where there is none yet, what it would say."""
    run = Run(caller, month)
    made = {row["employee_id"]: row for row in caller.db.execute(SLIP + "AND p.month = %s", (run.first,))}
    return {
        "supported": run.first >= FIRST_MONTH,
        "people": [
            {
                "id": person["id"], "name": person["name"], "phone": person["phone"], "title": person["title"], "store": person["store"],
                "left_on": person["left_on"], "ready": run.ends(person) <= today(),
                "advance": run.advances.get(person["id"], 0), "due": run.due.get(person["id"], 0),
                "pay_to": run.terms[person["id"]][-1].pay_to if person["id"] in run.terms else "",
                **run.figures(person), "payslip": made.get(person["id"]), "extras": run.extras.get(person["id"], []),
            } for person in run.people
        ],
        # People who left before this month and still get money.
        "left": [row for row in caller.db.execute(
            "SELECT e.id, e.name, e.left_on, sum(x.amount)::bigint AS due, coalesce((SELECT t.pay_to FROM pay_terms t "
            "  WHERE t.employee_id = e.id ORDER BY t.starts DESC, t.seq DESC LIMIT 1), '') AS pay_to "
            "FROM employees e JOIN staff_entries x ON x.employee_id = e.id AND x.account = 'salary' WHERE e.left_on < %s "
            "GROUP BY e.id HAVING sum(x.amount) > 0 ORDER BY e.name", (run.first,))],
    }


class Extra(BaseModel):
    id: UUID
    employee_ids: Annotated[list[UUID], Field(min_length=1, max_length=500)]
    day: date
    amount: Annotated[int, Field(ge=-1_000_000_000, le=1_000_000_000)]  # less than nothing is taken off
    note: Annotated[Note, Field(min_length=1)]
    kind: Literal["extra", "arrears", "leaving"] = "extra"


def refuse_made_slip(caller: Caller, employee_id: UUID, day: date) -> None:
    if caller.db.execute(SLIP + "AND p.month = %s AND p.employee_id = %s", (day.replace(day=1), employee_id)).fetchone():
        raise HTTPException(409, "The payslip for this month is made already. Cancel it first.")


@router.post("/api/staff-extras", status_code=204)
def add_extra(body: Extra, caller: EditSalaries):
    """A festival bonus for everybody, or something to take off, noted when it happens. The
    payslip of that month counts it by itself."""
    if not body.amount:
        raise HTTPException(422, "Enter an amount")
    for employee_id in sorted(set(body.employee_ids)):
        find_employee(caller, employee_id)
        refuse_made_slip(caller, employee_id, body.day)
        caller.db.execute(
            "INSERT INTO staff_extras (id, business_id, employee_id, day, amount, note, kind, user_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT DO NOTHING",
            (uuid5(body.id, str(employee_id)), caller.business_id, employee_id, body.day, body.amount, body.note, body.kind, caller.user_id))


@router.delete("/api/staff-extras/{extra_id}", status_code=204)
def drop_extra(extra_id: UUID, caller: EditSalaries):
    found = caller.db.execute("SELECT employee_id, day FROM staff_extras WHERE id = %s", (extra_id,)).fetchone()
    if not found:
        raise HTTPException(404, "Not found")
    find_employee(caller, found["employee_id"])
    refuse_made_slip(caller, found["employee_id"], found["day"])
    caller.db.execute("DELETE FROM staff_extras WHERE id = %s", (extra_id,))


def work_out(run: Run, slip: Slip) -> tuple[dict, dict]:
    person = next((one for one in run.people if one["id"] == slip.employee_id), None)
    if not person:
        raise HTTPException(404, "This employee did not work here in this month")
    name = person["name"]
    if (slip.recover or 0) > run.advances.get(person["id"], 0):
        raise HTTPException(422, f"{name} does not owe this much")
    figures = run.figures(person, slip.bonus, slip.deduction, slip.recover)
    if figures.pop("no_terms"):
        raise HTTPException(422, f"Set {name}'s salary from the day they joined first")
    if figures["net"] < 0:
        raise HTTPException(422, f"More is taken off than {name} earned")
    return person, figures


@router.post("/api/payslips/preview")
def preview_payslip(body: Preview, caller: EditSalaries):
    return work_out(Run(caller, body.month, body.slip.employee_id), body.slip)[1]


@router.post("/api/payslips", status_code=204)
def make_payslips(body: Slips, caller: EditSalaries):
    """All of them or none."""
    first, _ = month_days(body.month)
    if first < FIRST_MONTH:
        raise HTTPException(422, "Payslips can be made from October 2026 on")
    slips = sorted(body.slips, key=lambda one: one.employee_id)
    if len({slip.employee_id for slip in slips}) < len(slips):
        raise HTTPException(422, "Each employee gets one payslip")
    # Hold everyone before reading, so that no mark or advance slips in between.
    for slip in slips:
        find_employee(caller, slip.employee_id)
    run = Run(caller, body.month)
    for slip in slips:
        make_payslip(caller, run, slip)


def make_payslip(caller: Caller, run: Run, slip: Slip) -> None:
    lock(caller, slip.id)
    request_hash = fingerprint(slip)
    old = caller.db.execute(
        "SELECT request_hash, month FROM payslips WHERE id = %s", (slip.id,)).fetchone()
    if old:
        if (old["request_hash"], old["month"]) != (request_hash, run.first):
            raise HTTPException(409, "Something different was already saved with this ID")
        return
    person, figures = work_out(run, slip)
    name, ends = person["name"], run.ends(person)
    if ends > today():
        raise HTTPException(422, f"{name}'s month is not over yet")
    refuse_locked(caller, ends)
    if caller.db.execute(SLIP + "AND p.month = %s AND p.employee_id = %s", (run.first, person["id"])).fetchone():
        raise HTTPException(409, f"{name} already has a payslip for this month")
    if figures["net"] != slip.net:
        raise HTTPException(409, f"The figures for {name} have changed. Reload the page and check them again.")
    # The cost belongs to the month that was worked. The advance is settled today.
    at = min(datetime.now(UTC), day_start(ends) + timedelta(hours=12))
    values = {
        "id": slip.id, "business_id": caller.business_id, "employee_id": person["id"],
        "number": next_number(caller, "PAY", at), "month": run.first, "at": at, **figures,
        "days": Jsonb(figures["days"]), "note": slip.note, "user_id": caller.user_id, "request_hash": request_hash,
    }
    caller.db.execute(
        f"INSERT INTO payslips ({', '.join(values)}) VALUES ({', '.join(['%s'] * len(values))})",
        list(values.values()),
    )
    recovered = figures["recovered"]
    add_entry(caller, person["id"], "salary", "earned", figures["net"] + recovered, payslip_id=slip.id, at=at)
    if recovered:
        for account in ("salary", "advance"):
            add_entry(caller, person["id"], account, "recovered", -recovered, payslip_id=slip.id)


@router.post("/api/payslips/{payslip_id}/cancel", status_code=204)
def cancel_payslip(payslip_id: UUID, caller: EditSalaries):
    slip = caller.db.execute("SELECT employee_id, net, at FROM payslips WHERE id = %s", (payslip_id,)).fetchone()
    if not slip:
        raise HTTPException(404, "Not found")
    find_employee(caller, slip["employee_id"])
    if caller.db.execute("SELECT 1 FROM payslip_cancels WHERE payslip_id = %s", (payslip_id,)).fetchone():
        return
    if staff_balances(caller, "salary")[slip["employee_id"]] < slip["net"]:
        raise HTTPException(409, "This salary was already paid. Cancel the payment first.")
    refuse_locked(caller, slip["at"].astimezone(IST).date())
    caller.db.execute(
        "INSERT INTO payslip_cancels (payslip_id, business_id, user_id) VALUES (%s, %s, %s)",
        (payslip_id, caller.business_id, caller.user_id),
    )
    # Dated like the entries they cancel, so that the books of that month are right again.
    for entry in caller.db.execute(
        "SELECT * FROM staff_entries WHERE payslip_id = %s ORDER BY seq", (payslip_id,)).fetchall():
        add_entry(caller, entry["employee_id"], entry["account"], entry["kind"], -entry["amount"],
                  payslip_id=payslip_id, reverses=entry["id"], at=entry["at"])


# ---- What staff spend for the shop ----


def spend(caller: Caller, employee_id: UUID, expense_id: UUID, amount: int) -> None:
    """The employee paid an expense. It lowers the advance they owe, and the rest is owed to them.
    In the money entries it comes in and goes out again, so the drawer stays as it is."""
    person = find_employee(caller, employee_id)
    store = caller.store or person["store_id"]
    back = min(max(staff_balances(caller, "advance").get(employee_id, 0), 0), amount)
    for part, account, kind, money in ((back, "advance", "repaid", "staff_advance"), (amount - back, "salary", "spent", "salary")):
        if part:
            entry = uuid5(expense_id, account)
            record(caller, store, "cash", part, money, id=entry, note="Spent for the shop")
            add_entry(caller, employee_id, account, kind, part if account == "salary" else -part, id=entry, note="Spent for the shop")


def unspend(caller: Caller, expense_id: UUID) -> None:
    for account in ("advance", "salary"):
        entry = uuid5(expense_id, account)
        if caller.db.execute("SELECT 1 FROM staff_entries WHERE id = %s", (entry,)).fetchone():
            cancel_entry(caller, entry, account, "The shop already paid this back. Cancel that payment first.")


# ---- Paying salaries ----


class SalaryPayment(BaseModel):
    id: UUID
    employee_id: UUID
    method: Method
    amount: Annotated[Paise, Field(gt=0)]
    account: UUID | None = None  # another bank account than the main one
    note: Note = ""


@router.get("/api/salary-payments/{employee_id}")
def salary_entries(employee_id: UUID, caller: SeeSalaries):
    """What was earned and paid, and all payslips."""
    return pay_history(caller, employee_id)


def pay_history(caller: Caller, employee_id: UUID) -> dict:
    return {
        "due": staff_balances(caller, "salary").get(employee_id, 0),
        "advance": staff_balances(caller, "advance").get(employee_id, 0),
        "entries": entries_of(caller, employee_id, "salary"),
        "payslips": caller.db.execute(SLIP + "AND p.employee_id = %s ORDER BY p.month DESC", (employee_id,)).fetchall(),
    }


@router.post("/api/salary-payments", status_code=204)
def pay_salary(body: SalaryPayment, caller: EditSalaries):
    person = find_employee(caller, body.employee_id)
    if seen_before(caller, body.id, body.employee_id, "paid", -body.amount):
        return
    if body.amount > staff_balances(caller, "salary").get(body.employee_id, 0):
        raise HTTPException(409, f"This is more than {person['name']} has to get. Give the rest as an advance.")
    another_bank(caller, body.account, body.method)
    record(caller, caller.store or person["store_id"], body.method, -body.amount, "salary",
           id=body.id, note="Salary", account=body.account)
    add_entry(caller, body.employee_id, "salary", "paid", -body.amount, id=body.id, note=body.note)


@router.post("/api/salary-payments/{entry_id}/cancel", status_code=204)
def cancel_salary_payment(entry_id: UUID, caller: EditSalaries):
    cancel_entry(caller, entry_id, "salary", "This payment cannot be cancelled")


# ---- For the staff themselves ----


@router.get("/api/me/pay")
def my_pay(caller: SignedIn):
    """Only ever about the person who is signed in."""
    with every_store(caller):
        person = caller.db.execute(
            "SELECT id, name, leave_days, (SELECT name FROM stores s WHERE s.id = store_id) AS store FROM employees WHERE user_id = %s", (caller.user_id,)
        ).fetchone()
        if not person:
            raise HTTPException(404, "Your login is not linked to an employee")
        first = today().replace(day=1)
        marks = caller.db.execute(
            f"SELECT day, status, overtime, late FROM ({MARKS}) m WHERE employee_id = %(me)s ORDER BY day DESC",
            {"first": first - timedelta(days=31), "last": first + timedelta(days=31), "me": person["id"]},
        ).fetchall()
        return {"name": person["name"], "leave_days": person["leave_days"], "marks": marks,
                "leave_left": leave_left(caller, today(), person["id"])[person["id"]],
                "leave": caller.db.execute(
                    "SELECT id, first, last, half, reason, approved FROM leave_requests WHERE employee_id = %s "
                    "ORDER BY first DESC LIMIT 30", (person["id"],)).fetchall(),
                "clock": caller.db.execute(
                    "SELECT id, at, going FROM clockings WHERE employee_id = %s AND at >= %s ORDER BY at", (person["id"], day_start(today()))).fetchall(),
                **pay_history(caller, person["id"])}
