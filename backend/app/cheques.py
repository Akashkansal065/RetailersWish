"""Cheques that customers gave, and that the shop gave to suppliers, until they are paid.

The dues change when the cheque goes to the bank, not when it changes hands. One that bounces brings
them back, and may add what the bank took for it.
"""

from datetime import date
from typing import Annotated
from uuid import UUID, uuid5

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core import Caller, lock, needs, one_store, today
from app.fields import MAX_AMOUNT, Note, Paise
from app.money import another_bank, record
from app.parties import add_entry, find_party, reverse_payment

router = APIRouter()

See = Annotated[Caller, needs("customers.list.view", "suppliers.list.view")]
Edit = Annotated[Caller, needs("customers.payments.edit", "suppliers.payments.edit")]
Short = Annotated[str, Field(max_length=60)]


class NewCheque(BaseModel):
    id: UUID
    party_id: UUID
    number: Annotated[str, Field(min_length=1, max_length=30)]
    bank: Short = ""
    day: date
    amount: Annotated[int, Field(gt=0, le=MAX_AMOUNT)]
    note: Note = ""


class Banked(BaseModel):
    account: UUID | None = None  # the bank account, or None for the main one


class Bounced(BaseModel):
    charge: Paise = 0  # what the customer has to pay for it


LISTING = (
    "SELECT c.id, c.party_id, p.name AS party, p.kind, p.phone, c.number, c.bank, c.day, c.amount, c.note, c.state, c.changed_on, "
    "  s.name AS store FROM cheques c JOIN parties p ON p.id = c.party_id JOIN stores s ON s.id = c.store_id "
)


@router.get("/api/cheques")
def cheques(caller: See):
    kinds = [kind for kind in ("customer", "supplier") if caller.can(f"{kind}s.list.view")]
    return caller.db.execute(
        LISTING + "WHERE p.kind = ANY(%s) AND (c.state = 'waiting' OR c.changed_on > current_date - 90) "
        "ORDER BY c.state = 'waiting' DESC, c.day, p.name LIMIT 2000", (kinds,)).fetchall()


def add(caller: Caller, body: NewCheque) -> None:
    values = body.model_dump() | {"business_id": caller.business_id, "store_id": one_store(caller), "user_id": caller.user_id}
    caller.db.execute(
        f"INSERT INTO cheques ({', '.join(values)}) VALUES ({', '.join(['%s'] * len(values))}) ON CONFLICT (id) DO NOTHING",
        list(values.values()))


def may_change(caller: Caller, kind: str) -> None:
    if not caller.can(f"{kind}s.payments.edit"):
        raise HTTPException(403, "Your role does not allow this")


@router.post("/api/cheques", status_code=204)
def add_cheque(body: NewCheque, caller: Edit):
    party = caller.db.execute("SELECT kind FROM parties WHERE id = %s", (body.party_id,)).fetchone()
    if not party:
        raise HTTPException(404, "No such customer or supplier")
    may_change(caller, party["kind"])
    find_party(caller, body.party_id, party["kind"])
    add(caller, body)


def held(caller: Caller, cheque_id: UUID, wanted: str, new: str) -> dict | None:
    """The cheque, or None when this was done before."""
    lock(caller, cheque_id)
    found = caller.db.execute(LISTING + "WHERE c.id = %s", (cheque_id,)).fetchone()
    if not found:
        raise HTTPException(404, "Not found")
    may_change(caller, found["kind"])
    if found["state"] == new:
        return None
    if found["state"] != wanted:
        raise HTTPException(409, "Someone already changed this cheque. Reload the page.")
    caller.db.execute("UPDATE cheques SET state = %s, changed_on = %s WHERE id = %s", (new, today(), cheque_id))
    return found


@router.post("/api/cheques/{cheque_id}/banked", status_code=204)
def bank(cheque_id: UUID, body: Banked, caller: Edit):
    """A customer's cheque went to the bank, or the bank paid one of the shop's."""
    another_bank(caller, body.account, "bank")
    if not (found := held(caller, cheque_id, "waiting", "banked")):
        return
    if found["day"] > today():
        raise HTTPException(409, f"This cheque is for {found['day']:%d-%m-%Y}. The bank does not take it before.")
    note, sign = f"Cheque {found['number']}", 1 if found["kind"] == "customer" else -1
    add_entry(caller, found["party_id"], -found["amount"], "payment", id=cheque_id, note=note)
    record(caller, one_store(caller), "bank", sign * found["amount"], f"{found['kind']}_payment", note=note,
           party_entry_id=cheque_id, account=body.account)


@router.post("/api/cheques/{cheque_id}/bounced", status_code=204)
def bounce(cheque_id: UUID, body: Bounced, caller: Edit):
    if not (found := held(caller, cheque_id, "banked", "bounced")):
        return
    if body.charge and found["kind"] != "customer":
        raise HTTPException(422, "Enter what your bank took as a bank charge")
    reverse_payment(caller, found["party_id"], cheque_id)
    if body.charge:  # Less of the expense "Dues let go", and more dues.
        add_entry(caller, found["party_id"], body.charge, "let_go", id=uuid5(cheque_id, "charge"),
                  note=f"Charge for cheque {found['number']}, which bounced")


@router.post("/api/cheques/{cheque_id}/cancel", status_code=204)
def cancel(cheque_id: UUID, caller: Edit):
    """It was given back, or entered by mistake."""
    held(caller, cheque_id, "waiting", "cancelled")
