"""What one cashier took, from the cash they were given to the cash they hand over. It finds
who was short. The books still follow the closing of the whole drawer in app/money.py.

Cashiers count without seeing what is expected, so nobody can make the numbers fit."""

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.core import Caller, between, every_store, lock, needs, one_store
from app.fields import Note, Paise

router = APIRouter()

Own = Annotated[Caller, needs("billing.counter.edit", "money.closing.view")]
COUNTED = ("cash", "upi", "card")

# Bills made without internet arrive later with their own time, so this may still change after the end.
LISTING = (
    "SELECT s.id, s.at, s.opening, s.user_id, s.store_id, u.name AS cashier, t.name AS store, e.at AS ended_at, e.note, "
    "  e.cash, e.upi, e.card, x.* FROM shifts s JOIN users u ON u.id = s.user_id JOIN stores t ON t.id = s.store_id "
    "LEFT JOIN shift_ends e ON e.shift_id = s.id CROSS JOIN LATERAL (SELECT "
    + ", ".join(f"coalesce(sum(m.amount) FILTER (WHERE m.method = '{one}'), 0)::bigint AS took_{one}" for one in COUNTED)
    # Cash that this cashier took out of the drawer at a closing went to the safe.
    + ", (SELECT coalesce(sum(c.counted - c.kept), 0)::bigint FROM cash_closings c WHERE c.user_id = s.user_id "
    "    AND c.store_id = s.store_id AND c.at >= s.at AND (e.at IS NULL OR c.at < e.at)) AS to_safe"
    ", count(DISTINCT m.document_id) FILTER (WHERE m.kind = 'sale') AS bills FROM money_entries m "
    "  WHERE m.user_id = s.user_id AND m.store_id = s.store_id AND m.kind <> 'journal' "
    "    AND m.at >= s.at AND (e.at IS NULL OR m.at < e.at)) x "
)


def shown(caller: Caller, row: dict) -> dict:
    """The expected amounts and the differences are for whoever checks the cash."""
    took, safe = {one: row.pop(f"took_{one}") for one in COUNTED}, row.pop("to_safe")
    if caller.can("money.closing.view"):
        row["expected"] = took | {"cash": took["cash"] + row["opening"] - safe}
    return row


@router.get("/api/shifts")
def shifts(start: date, end: date, caller: Own):
    """Shifts that are open, and those of this period. A cashier sees only their own."""
    first, last = between(start, end)
    return [shown(caller, row) for row in caller.db.execute(
        LISTING + "WHERE (%(all)s OR s.user_id = %(me)s) AND (e.shift_id IS NULL OR (s.at >= %(first)s AND s.at < %(last)s)) "
        "ORDER BY (e.shift_id IS NULL) DESC, s.at DESC",
        {"all": caller.can("money.closing.view"), "me": caller.user_id, "first": first, "last": last}).fetchall()]


class Start(BaseModel):
    id: UUID
    opening: Paise


@router.post("/api/shifts", status_code=204)
def start_shift(body: Start, caller: Annotated[Caller, needs("billing.counter.edit")]):
    lock(caller, f"shift:{caller.user_id}")
    with every_store(caller):
        now = caller.db.execute(
            "SELECT s.id, t.name FROM shifts s JOIN stores t ON t.id = s.store_id WHERE s.user_id = %s "
            "AND NOT EXISTS (SELECT FROM shift_ends e WHERE e.shift_id = s.id)", (caller.user_id,)).fetchone()
        if now and now["id"] != body.id:
            raise HTTPException(409, f"Your shift at {now['name']} is still open. End it first.")
    caller.db.execute(
        "INSERT INTO shifts (id, business_id, store_id, user_id, opening) VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
        (body.id, caller.business_id, one_store(caller), caller.user_id, body.opening))


class End(BaseModel):
    cash: Paise
    upi: Paise = 0
    card: Paise = 0
    note: Note = ""


@router.post("/api/shifts/{shift_id}/end", status_code=204)
def end_shift(shift_id: UUID, body: End, caller: Own):
    """The cashier, or somebody who checks the cash when the cashier has left."""
    found = caller.db.execute("SELECT user_id FROM shifts WHERE id = %s", (shift_id,)).fetchone()
    if not found or (found["user_id"] != caller.user_id and not caller.can("money.closing.edit")):
        raise HTTPException(404, "Not found")
    lock(caller, f"shift:{found['user_id']}")
    if not caller.db.execute(
        "INSERT INTO shift_ends (shift_id, business_id, cash, upi, card, note, user_id) VALUES (%s, %s, %s, %s, %s, %s, %s) "
        "ON CONFLICT DO NOTHING",
        (shift_id, caller.business_id, body.cash, body.upi, body.card, body.note, caller.user_id)).rowcount:
        raise HTTPException(409, "This shift has already ended")
