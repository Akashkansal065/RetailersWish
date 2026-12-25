"""Income tax that the shop takes off when it pays rent, contractors or fees (TDS).

The shop sets each kind with its rate and its limits, as its accountant says. This only does the
sums, keeps the tax apart in the books, and lists it for the return.
"""

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, Field, StringConstraints

from app.core import Caller, between, every_store, lock, needs, today, update
from app.fields import MAX_AMOUNT, Name, Paise
from app.money import NOT_CANCELLED, Taken
from app.taxes import divide

router = APIRouter()

See = Annotated[Caller, needs("money.expenses.view")]
Edit = Annotated[Caller, needs("money.expenses.edit")]
Rate = Annotated[int, Field(ge=1, le=10000)]
Pan = Annotated[str, StringConstraints(strip_whitespace=True, to_upper=True, pattern=r"^([A-Za-z]{5}[0-9]{4}[A-Za-z])?$")]


class Kind(BaseModel):
    id: UUID
    name: Name
    code: Annotated[str, Field(max_length=20)] = ""
    rate_bp: Rate
    no_pan_bp: Rate = 2000
    one_limit: Paise = 0
    year_limit: Paise = 0


class KindEdit(BaseModel):
    name: Name = None
    code: Annotated[str, Field(max_length=20)] = None
    rate_bp: Rate = None
    no_pan_bp: Rate = None
    one_limit: Paise = None
    year_limit: Paise = None
    active: bool = None


@router.get("/api/tds-kinds")
def kinds(caller: See):
    return caller.db.execute("SELECT * FROM tds_kinds ORDER BY name").fetchall()


@router.post("/api/tds-kinds", status_code=204)
def add_kind(body: Kind, caller: Edit):
    values = body.model_dump() | {"business_id": caller.business_id}
    try:
        caller.db.execute(
            f"INSERT INTO tds_kinds ({', '.join(values)}) VALUES ({', '.join(['%s'] * len(values))}) ON CONFLICT (id) DO NOTHING",
            list(values.values()))
    except UniqueViolation:
        raise HTTPException(409, "There is already one with this name") from None


@router.patch("/api/tds-kinds/{kind_id}", status_code=204)
def edit_kind(kind_id: UUID, body: KindEdit, caller: Edit):
    try:
        update(caller, "tds_kinds", kind_id, body)
    except UniqueViolation:
        raise HTTPException(409, "There is already one with this name") from None


def year_start(day: date) -> date:
    return date(day.year if day.month >= 4 else day.year - 1, 4, 1)


class Ask(BaseModel):
    kind_id: UUID
    payee: Name
    pan: Pan = ""
    amount: Annotated[int, Field(gt=0, le=MAX_AMOUNT)]  # without GST
    day: date | None = None


@router.post("/api/tds-kinds/work-out")
def work_out(body: Ask, caller: Edit):
    """How much to take off. Once the year's limit is passed, earlier payments of the year count too."""
    kind = caller.db.execute("SELECT * FROM tds_kinds WHERE id = %s", (body.kind_id,)).fetchone()
    if not kind:
        raise HTTPException(404, "Not found")
    day = body.day or today()
    first = year_start(day)
    with every_store(caller):
        before = caller.db.execute(
            "SELECT coalesce(sum(t.paid), 0)::bigint AS paid, coalesce(sum(t.tds), 0)::bigint AS tds FROM tds_payments t "
            f"JOIN money_entries m ON m.id = t.id WHERE t.kind_id = %s AND {NOT_CANCELLED} "
            "AND CASE WHEN %s <> '' THEN t.pan = %s ELSE t.pan = '' AND lower(t.payee) = lower(%s) END "
            "AND (m.at AT TIME ZONE 'Asia/Kolkata')::date BETWEEN %s AND %s",
            (body.kind_id, body.pan, body.pan, body.payee, first, date(first.year + 1, 3, 31))).fetchone()
    total = before["paid"] + body.amount
    rate = kind["rate_bp"] if body.pan else max(kind["no_pan_bp"], kind["rate_bp"])
    # Without a limit it is always taken off.
    limits = kind["one_limit"] or kind["year_limit"]
    if not limits:
        base = body.amount
    elif kind["year_limit"] and total > kind["year_limit"]:
        base = None  # everything of the year, less what was taken off already
    elif kind["one_limit"] and body.amount > kind["one_limit"]:
        base = body.amount
    else:
        base = 0
    tds = max(divide(total * rate, 1_000_000) * 100 - before["tds"], 0) if base is None else divide(base * rate, 1_000_000) * 100
    return {"tds": min(tds, body.amount), "rate_bp": rate, "year": total, "before": before["paid"]}


def take_off(caller: Caller, expense_id: UUID, body: Taken, paid: int) -> None:
    lock(caller, f"tds:{body.kind_id}")
    if not caller.db.execute("SELECT 1 FROM tds_kinds WHERE id = %s", (body.kind_id,)).fetchone():
        raise HTTPException(404, "No such kind of tax")
    caller.db.execute(
        "INSERT INTO tds_payments (id, business_id, kind_id, payee, pan, paid, tds) VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (expense_id, caller.business_id, body.kind_id, body.payee, body.pan, paid, body.tds))


@router.get("/api/tds")
def taken(start: date, end: date, caller: See):
    """For the deposit of a month and the return of a quarter."""
    first, last = between(start, end)
    return caller.db.execute(
        "SELECT t.id, m.at, k.name AS kind, k.code, t.payee, t.pan, t.paid, t.tds FROM tds_payments t JOIN tds_kinds k ON k.id = t.kind_id "
        f"JOIN money_entries m ON m.id = t.id WHERE m.at >= %s AND m.at < %s AND {NOT_CANCELLED} ORDER BY m.at, t.payee",
        (first, last)).fetchall()


