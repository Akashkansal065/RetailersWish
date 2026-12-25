"""Payments, expenses, cash closing and the day book."""

from calendar import monthrange
from datetime import date, timedelta
from typing import Annotated, Literal
from uuid import UUID, uuid5

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StringConstraints

from app.core import (
    Caller,
    between,
    day_start,
    every_store,
    lock,
    locked_until,
    needs,
    one_store,
    refuse_locked,
    today,
)
from app.fields import Gstin, Name, Note, Paise
from app.taxes import inside, on_top

router = APIRouter()

Method = Literal["cash", "upi", "card", "bank"]


class Payment(BaseModel):
    method: Method
    amount: Annotated[int, Field(gt=0, le=1_000_000_000_000)]


def record(caller: Caller, store: UUID, method: str, amount: int, kind: str, **more) -> UUID:
    """Write one money entry. The shared lock lets a cash closing wait for us."""
    lock(caller, f"cash:{store}", shared=True)
    values = {
        "business_id": caller.business_id, "user_id": caller.user_id, "store_id": store,
        "method": method, "amount": amount, "kind": kind, **more,
    }
    return caller.db.execute(
        f"INSERT INTO money_entries ({', '.join(values)}) "
        f"VALUES ({', '.join(['%s'] * len(values))}) RETURNING id", list(values.values()),
    ).fetchone()["id"]


def moment(caller: Caller, day: date | None, method: str) -> dict:
    """The date in the books for money that moved on an earlier day. Cash is counted in the
    drawer, so it moves on the day it is entered."""
    if not day or day == today():
        return {}
    if day > today() or day.year < 2000:
        raise HTTPException(422, "The date is wrong")
    if method == "cash":
        raise HTTPException(422, "Cash is entered on the day it moves, because the drawer is counted")
    refuse_locked(caller, day)
    return {"at": day_start(day) + timedelta(hours=12)}


def reverse_money(caller: Caller, entry: dict) -> None:
    record(
        caller, entry["store_id"], entry["method"], -entry["amount"], "reversal",
        category=entry["category"], note=f"Cancels: {entry['note']}"[:300], reverses=entry["id"],
    )


# ---- Expenses ----

NOT_COSTS = ("Cash taken by owner", "Cash put in the bank")
EQUIPMENT = "Equipment"  # app/assets.py moves this category from the expenses to what the shop owns


class ExpenseTax(BaseModel):
    """The GST on the bill for an expense."""

    supplier: Name
    gstin: Gstin | None = None
    bill_number: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    bill_day: date
    gst_bp: Annotated[int, Field(gt=0, le=10000)]
    interstate: bool = False
    reverse: bool = False  # The shop pays the tax to the government instead of to the supplier.
    claim: bool = True


class Expense(BaseModel):
    id: UUID
    method: Method
    amount: Annotated[Paise, Field(gt=0)]  # what was paid
    category: Name
    note: Note = ""
    tax: ExpenseTax | None = None
    day: date | None = None  # when it was paid, if not today
    employee_id: UUID | None = None  # who paid it from their own pocket


NOT_CANCELLED = "NOT EXISTS (SELECT FROM money_entries r WHERE r.reverses = m.id)"


@router.get("/api/expenses")
def expenses(start: date, end: date, caller: Annotated[Caller, needs("money.expenses.view")]):
    return caller.db.execute(
        "SELECT m.id, m.at, m.method, -m.amount AS amount, m.category, m.note, u.name AS by, "
        f"      s.name AS store, NOT {NOT_CANCELLED} AS cancelled, t.supplier, t.gstin, t.bill_number, "
        "       t.bill_day, t.gst_bp, t.cgst + t.sgst + t.igst AS gst, t.claimed, t.reverse "
        "FROM money_entries m JOIN users u ON u.id = m.user_id JOIN stores s ON s.id = m.store_id "
        "LEFT JOIN expense_taxes t ON t.entry_id = m.id "
        "WHERE m.kind = 'expense' AND m.at >= %s AND m.at < %s ORDER BY m.seq DESC",
        between(start, end),
    ).fetchall()


def tax_row(caller: Caller, body: Expense) -> dict | None:
    if not (tax := body.tax):
        return None
    scheme = caller.db.execute("SELECT gst_scheme FROM businesses").fetchone()["gst_scheme"]
    if body.category in NOT_COSTS:
        raise HTTPException(422, "Moving money has no GST")
    if scheme == "unregistered":
        raise HTTPException(422, "Only a shop that is registered for GST can enter this")
    if tax.bill_day > today():
        raise HTTPException(422, "The date of the bill is in the future")
    if not tax.reverse and not tax.gstin:
        raise HTTPException(422, "Enter the supplier's GSTIN. Without it there is no GST to enter.")
    sums = (on_top if tax.reverse else inside)(body.amount, tax.gst_bp, tax.interstate)
    last = locked_until(caller)
    return {
        "supplier": tax.supplier, "gstin": tax.gstin, "bill_number": tax.bill_number, "bill_day": tax.bill_day,
        # That month's GST may be filed already, so a late bill counts from today.
        "tax_day": today() if last and tax.bill_day <= last else tax.bill_day,
        "gst_bp": tax.gst_bp, **sums._asdict(), "claimed": tax.claim and scheme == "regular", "reverse": tax.reverse,
    }


@router.post("/api/expenses", status_code=204)
def add_expense(body: Expense, caller: Annotated[Caller, needs("money.expenses.edit")]):
    from app.payroll import spend  # which needs this file itself

    if body.employee_id and body.method != "cash":
        raise HTTPException(422, "What an employee spent did not leave the shop's bank")
    if enter_expense(caller, one_store(caller), body) and body.employee_id:
        spend(caller, body.employee_id, body.id, body.amount)


def enter_expense(caller: Caller, store: UUID, body: Expense) -> bool:
    """Says whether it is new."""
    lock(caller, body.id)
    with every_store(caller):
        old = caller.db.execute(
            "SELECT m.method, -m.amount AS amount, m.category, m.note, t.supplier, t.gstin, t.bill_number, t.bill_day, "
            "  t.gst_bp, t.reverse FROM money_entries m LEFT JOIN expense_taxes t ON t.entry_id = m.id WHERE m.id = %s",
            (body.id,),
        ).fetchone()
    if old:
        asked = body.model_dump()
        asked |= asked["tax"] or {}
        if any(value != asked.get(key) for key, value in old.items()):
            raise HTTPException(409, "Something different was already saved with this ID")
        return False
    tax = tax_row(caller, body)
    record(
        caller, store, body.method, -body.amount, "expense",
        id=body.id, category=body.category, note=body.note, **moment(caller, body.day, body.method),
    )
    if tax:
        values = {"entry_id": body.id, "business_id": caller.business_id, **tax}
        caller.db.execute(
            f"INSERT INTO expense_taxes ({', '.join(values)}) VALUES ({', '.join(['%s'] * len(values))})",
            list(values.values()),
        )
    return True


@router.post("/api/expenses/{expense_id}/cancel", status_code=204)
def cancel_expense(expense_id: UUID, caller: Annotated[Caller, needs("money.expenses.edit")]):
    lock(caller, expense_id)
    entry = caller.db.execute(
        f"SELECT m.*, NOT {NOT_CANCELLED} AS cancelled "
        "FROM money_entries m WHERE m.id = %s AND m.kind = 'expense'", (expense_id,),
    ).fetchone()
    if not entry:
        raise HTTPException(404, "Not found")
    if not entry["cancelled"]:
        from app.payroll import unspend

        unspend(caller, expense_id)
        reverse_money(caller, entry)


# ---- Expenses that repeat every month ----


class Repeating(BaseModel):
    id: UUID
    category: Name
    amount: Annotated[Paise, Field(gt=0)]
    method: Method
    note: Note = ""
    day: Annotated[int, Field(ge=1, le=31)]


def next_time(day: int, after: date) -> date:
    """The next date with this day of the month, or the last day of a shorter month."""
    month = after.replace(day=1)
    while True:
        found = month.replace(day=min(day, monthrange(month.year, month.month)[1]))
        if found > after:
            return found
        month = (month + timedelta(days=32)).replace(day=1)


@router.get("/api/repeating-expenses")
def repeating(caller: Annotated[Caller, needs("money.expenses.view")]):
    return caller.db.execute(
        "SELECT r.id, r.category, r.amount, r.method, r.note, r.day, r.next_on, s.name AS store "
        "FROM repeating_expenses r JOIN stores s ON s.id = r.store_id WHERE r.active ORDER BY r.next_on, r.category"
    ).fetchall()


@router.post("/api/repeating-expenses", status_code=204)
def add_repeating(body: Repeating, caller: Annotated[Caller, needs("money.expenses.edit")]):
    """The first one enters itself on the next such day, today included."""
    caller.db.execute(
        "INSERT INTO repeating_expenses (id, business_id, store_id, category, amount, method, note, day, next_on, user_id) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
        (body.id, caller.business_id, one_store(caller), body.category, body.amount, body.method, body.note,
         body.day, next_time(body.day, today() - timedelta(days=1)), caller.user_id),
    )


@router.post("/api/repeating-expenses/{expense_id}/stop", status_code=204)
def stop_repeating(expense_id: UUID, caller: Annotated[Caller, needs("money.expenses.edit")]):
    if not caller.db.execute(
        "UPDATE repeating_expenses SET active = false WHERE id = %s", (expense_id,)
    ).rowcount:
        raise HTTPException(404, "Not found")


def enter_repeating(caller: Caller) -> int:
    """Enter what has come due. The nightly jobs run this, and running it twice changes nothing."""
    due = caller.db.execute(
        "SELECT * FROM repeating_expenses WHERE active AND next_on <= %s FOR UPDATE", (today(),)
    ).fetchall()
    for one in due:
        day = one["next_on"]
        while day <= today():  # After a pause every month that was missed is entered.
            enter_expense(caller, one["store_id"], Expense(
                id=uuid5(one["id"], str(day)), method=one["method"], amount=one["amount"], category=one["category"],
                note=f"{one['note']} (monthly, due {day:%d-%m-%Y})".strip()[:300]))
            day = next_time(one["day"], day)
        caller.db.execute("UPDATE repeating_expenses SET next_on = %s WHERE id = %s", (day, one["id"]))
    return len(due)


# ---- Cash closing ----


class Closing(BaseModel):
    id: UUID
    counted: Paise
    kept: Paise
    note: Note = ""


def drawer(caller: Caller, store: UUID) -> dict:
    """Cash that should be in the drawer: what was kept last time, plus cash since then."""
    last = caller.db.execute(
        "SELECT at, kept, last_seq FROM cash_closings WHERE store_id = %s "
        "ORDER BY last_seq DESC, at DESC LIMIT 1", (store,),
    ).fetchone() or {"at": None, "kept": 0, "last_seq": 0}
    since = caller.db.execute(
        "SELECT kind, sum(amount)::bigint AS amount, max(seq) AS last_seq FROM money_entries "
        "WHERE store_id = %s AND method = 'cash' AND seq > %s GROUP BY kind ORDER BY kind",
        (store, last["last_seq"]),
    ).fetchall()
    return {
        "since": last["at"],
        "opening": last["kept"],
        "movements": [{"kind": row["kind"], "amount": row["amount"]} for row in since],
        "expected": last["kept"] + sum(row["amount"] for row in since),
        "last_seq": max([last["last_seq"], *(row["last_seq"] for row in since)]),
    }


@router.get("/api/closing")
def closing(caller: Annotated[Caller, needs("money.closing.view")]):
    store = one_store(caller)
    now = drawer(caller, store)
    del now["last_seq"]
    past = caller.db.execute(
        "SELECT c.id, c.at, c.expected, c.counted, c.counted - c.expected AS difference, c.kept, "
        "       c.note, u.name AS by "
        "FROM cash_closings c JOIN users u ON u.id = c.user_id WHERE c.store_id = %s "
        "ORDER BY c.at DESC LIMIT 60", (store,),
    ).fetchall()
    return {"now": now, "past": past}


@router.post("/api/closing")
def close_cash(body: Closing, caller: Annotated[Caller, needs("money.closing.edit")]):
    if body.kept > body.counted:
        raise HTTPException(422, "You cannot keep more cash than you counted")
    store = one_store(caller)
    lock(caller, f"cash:{store}")
    with every_store(caller):
        done = caller.db.execute(
            "SELECT expected, counted FROM cash_closings WHERE id = %s", (body.id,)
        ).fetchone()
    if not done:
        now = drawer(caller, store)
        done = caller.db.execute(
            "INSERT INTO cash_closings "
            "(id, business_id, store_id, last_seq, expected, counted, kept, note, user_id) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING expected, counted",
            (body.id, caller.business_id, store, now["last_seq"], now["expected"],
             body.counted, body.kept, body.note, caller.user_id),
        ).fetchone()
    return {**done, "difference": done["counted"] - done["expected"]}


# ---- Day book ----


@router.get("/api/daybook")
def daybook(start: date, end: date, caller: Annotated[Caller, needs("money.daybook.view")]):
    """Every rupee in and out. A large period returns its newest 2,000 entries."""
    period = between(start, end)
    # The amounts must add up for everyone, but who got a salary is not for everyone.
    staff = [account for account, tab in (("salary", "salaries"), ("advance", "advances"))
             if caller.can(f"staff.{tab}.view")]
    return {
        "totals": caller.db.execute(
            "SELECT method, coalesce(sum(amount) FILTER (WHERE amount > 0), 0)::bigint AS money_in, "
            "       coalesce(-sum(amount) FILTER (WHERE amount < 0), 0)::bigint AS money_out "
            "FROM money_entries WHERE at >= %s AND at < %s GROUP BY method ORDER BY method", period,
        ).fetchall(),
        "entries": caller.db.execute(
            "SELECT m.id, m.at, m.kind, m.method, m.amount, m.category, m.note, u.name AS by, "
            "       d.number, coalesce(p.name, d.party_name, w.name, '') AS party, "
            "       s.name AS store "
            "FROM money_entries m JOIN users u ON u.id = m.user_id "
            "JOIN stores s ON s.id = m.store_id "
            "LEFT JOIN documents d ON d.id = m.document_id "
            "LEFT JOIN party_entries e ON e.id = m.party_entry_id "
            "LEFT JOIN crate_moves c ON c.id = m.id "
            "LEFT JOIN parties p ON p.id = coalesce(e.party_id, c.party_id) "
            "LEFT JOIN staff_entries f ON f.id = coalesce(m.reverses, m.id) AND f.account = ANY (%s) "
            "LEFT JOIN employees w ON w.id = f.employee_id "
            "WHERE m.at >= %s AND m.at < %s ORDER BY m.at DESC, m.seq DESC LIMIT 2000", (staff, *period),
        ).fetchall(),
    }
