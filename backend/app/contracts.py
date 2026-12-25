"""Charges that come back every few months, such as rent or a service contract, with the visits they promise."""

from datetime import date, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException
from psycopg.errors import ForeignKeyViolation
from pydantic import BaseModel, Field, model_validator

from app.core import Caller, needs, today, update
from app.fields import Note, Paise, Qty
from app.members import months_after

router = APIRouter()

See = Annotated[Caller, needs("services.rounds.view")]
Edit = Annotated[Caller, needs("services.rounds.edit")]


class NewContract(BaseModel):
    id: UUID
    party_id: UUID
    item_id: UUID
    qty: Qty = 1000
    price: Paise
    every: Annotated[int, Field(ge=1, le=60)] = 1
    next_on: date
    ends: date | None = None
    visits: Annotated[int, Field(ge=0, le=100)] = 0  # spread between the first and the last day
    note: Note = ""

    @model_validator(mode="after")
    def dates_fit(self):
        if self.ends and self.ends < self.next_on:
            raise ValueError("the last day is before the first day")
        if self.visits and not self.ends:
            raise ValueError("visits need a last day")
        return self


class ContractEdit(BaseModel):
    price: Paise = None
    next_on: date = None
    ends: date | None = None
    note: Note = None


class Billed(BaseModel):
    on: date  # the day that this bill is for


class Visit(BaseModel):
    due: date = None
    done_on: date | None = None


@router.get("/api/contracts")
def contracts(caller: See):
    return caller.db.execute(
        "SELECT c.id, c.party_id, p.name AS customer, p.phone, c.item_id, i.name AS item, i.unit, c.qty, c.price, c.every, "
        "  c.next_on, c.ends, c.note, c.next_on <= %(day)s AND (c.ends IS NULL OR c.next_on <= c.ends) AS due, "
        "  coalesce((SELECT jsonb_agg(jsonb_build_object('id', v.id, 'due', v.due, 'done_on', v.done_on) ORDER BY v.due, v.id) "
        "    FROM contract_visits v WHERE v.contract_id = c.id), '[]') AS visits "
        "FROM contracts c JOIN parties p ON p.id = c.party_id JOIN items i ON i.id = c.item_id "
        "WHERE c.ends IS NULL OR c.ends >= %(day)s - 60 OR c.next_on <= c.ends "
        "  OR EXISTS (SELECT FROM contract_visits v WHERE v.contract_id = c.id AND v.done_on IS NULL) "
        "ORDER BY due DESC, c.next_on, p.name", {"day": today()}).fetchall()


@router.post("/api/contracts", status_code=204)
def add_contract(body: NewContract, caller: Edit):
    values = body.model_dump(exclude={"visits"}) | {"business_id": caller.business_id, "user_id": caller.user_id}
    try:
        added = caller.db.execute(
            f"INSERT INTO contracts ({', '.join(values)}) VALUES ({', '.join(['%s'] * len(values))}) ON CONFLICT (id) DO NOTHING",
            list(values.values())).rowcount
    except ForeignKeyViolation:
        raise HTTPException(404, "No such customer or item") from None
    if added and body.visits:
        span = (body.ends - body.next_on).days
        for place in range(body.visits):
            caller.db.execute(
                "INSERT INTO contract_visits (business_id, contract_id, due) VALUES (%s, %s, %s)",
                (caller.business_id, body.id, body.next_on + timedelta(days=span * (2 * place + 1) // (2 * body.visits))))


@router.patch("/api/contracts/{contract_id}", status_code=204)
def edit_contract(contract_id: UUID, body: ContractEdit, caller: Edit):
    update(caller, "contracts", contract_id, body)


@router.post("/api/contracts/{contract_id}/billed", status_code=204)
def billed(contract_id: UUID, body: Billed, caller: Edit):
    """The bill for this day is made. Asking twice moves it only once."""
    found = caller.db.execute("SELECT next_on, every FROM contracts WHERE id = %s FOR UPDATE", (contract_id,)).fetchone()
    if not found:
        raise HTTPException(404, "Not found")
    if found["next_on"] == body.on:
        caller.db.execute("UPDATE contracts SET next_on = %s WHERE id = %s",
                          (months_after(body.on, found["every"]), contract_id))


@router.patch("/api/contract-visits/{visit_id}", status_code=204)
def visit(visit_id: UUID, body: Visit, caller: Edit):
    update(caller, "contract_visits", visit_id, body)
