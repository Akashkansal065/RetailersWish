"""Payments, expenses, cash closing and the day book."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core import Caller, between, every_store, lock, needs, one_store
from app.fields import Name, Note, Paise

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


def reverse_money(caller: Caller, entry: dict) -> None:
    record(
        caller, entry["store_id"], entry["method"], -entry["amount"], "reversal",
        category=entry["category"], note=f"Cancels: {entry['note']}"[:300], reverses=entry["id"],
    )


# ---- Expenses ----


class Expense(BaseModel):
    id: UUID
    method: Method
    amount: Annotated[Paise, Field(gt=0)]
    category: Name
    note: Note = ""


@router.get("/api/expenses")
def expenses(start: date, end: date, caller: Annotated[Caller, needs("money.expenses.view")]):
    return caller.db.execute(
        "SELECT m.id, m.at, m.method, -m.amount AS amount, m.category, m.note, u.name AS by, "
        "       s.name AS store, EXISTS (SELECT FROM money_entries r WHERE r.reverses = m.id) AS cancelled "
        "FROM money_entries m JOIN users u ON u.id = m.user_id JOIN stores s ON s.id = m.store_id "
        "WHERE m.kind = 'expense' AND m.at >= %s AND m.at < %s ORDER BY m.seq DESC",
        between(start, end),
    ).fetchall()


@router.post("/api/expenses", status_code=204)
def add_expense(body: Expense, caller: Annotated[Caller, needs("money.expenses.edit")]):
    lock(caller, body.id)
    with every_store(caller):
        old = caller.db.execute(
            "SELECT method, -amount AS amount, category, note FROM money_entries WHERE id = %s",
            (body.id,),
        ).fetchone()
    if old:
        if old != body.model_dump(exclude={"id"}):
            raise HTTPException(409, "Something different was already saved with this ID")
        return
    record(
        caller, one_store(caller), body.method, -body.amount, "expense",
        id=body.id, category=body.category, note=body.note,
    )


@router.post("/api/expenses/{expense_id}/cancel", status_code=204)
def cancel_expense(expense_id: UUID, caller: Annotated[Caller, needs("money.expenses.edit")]):
    lock(caller, expense_id)
    entry = caller.db.execute(
        "SELECT m.*, EXISTS (SELECT FROM money_entries r WHERE r.reverses = m.id) AS cancelled "
        "FROM money_entries m WHERE m.id = %s AND m.kind = 'expense'", (expense_id,),
    ).fetchone()
    if not entry:
        raise HTTPException(404, "Not found")
    if not entry["cancelled"]:
        reverse_money(caller, entry)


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
            "LEFT JOIN parties p ON p.id = e.party_id "
            "LEFT JOIN staff_entries f ON f.id = coalesce(m.reverses, m.id) AND f.account = ANY (%s) "
            "LEFT JOIN employees w ON w.id = f.employee_id "
            "WHERE m.at >= %s AND m.at < %s ORDER BY m.at DESC, m.seq DESC LIMIT 2000", (staff, *period),
        ).fetchall(),
    }
