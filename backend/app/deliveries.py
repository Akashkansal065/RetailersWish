"""Bills that are taken to the customer's home."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StringConstraints

from app.core import Caller, between, lock, needs
from app.fields import Note, Phone
from app.money import Payment, record
from app.parties import add_entry

router = APIRouter()

See = Annotated[Caller, needs("billing.deliveries.view")]
Edit = Annotated[Caller, needs("billing.deliveries.edit")]


class Delivery(BaseModel):
    address: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    phone: Phone = ""
    due: date | None = None


def add_delivery(caller: Caller, document_id: UUID, delivery: Delivery) -> None:
    caller.db.execute(
        "INSERT INTO deliveries (document_id, business_id, address, phone, due) "
        "VALUES (%s, %s, %s, %s, %s)",
        (document_id, caller.business_id, delivery.address, delivery.phone, delivery.due),
    )


LISTING = (
    "SELECT y.document_id AS id, d.number, d.at, d.party_id, d.party_name, d.total, y.address, "
    "  y.phone, y.due, s.name AS store, coalesce(e.kind, 'waiting') AS state, e.person, e.note, "
    "  e.at AS changed_at, "
    # What this bill left on the customer's account, less what was collected at the door.
    "  greatest(coalesce((SELECT sum(amount) FROM party_entries p WHERE p.document_id = d.id), 0) "
    "    - d.advance, 0)::bigint AS to_collect "
    "FROM deliveries y JOIN documents d ON d.id = y.document_id JOIN stores s ON s.id = d.store_id "
    "LEFT JOIN LATERAL (SELECT * FROM delivery_events v WHERE v.document_id = d.id "
    "  ORDER BY v.seq DESC LIMIT 1) e ON true "
)


@router.get("/api/deliveries")
def deliveries(start: date, end: date, caller: See):
    """Everything not delivered yet, and the bills of this period."""
    return caller.db.execute(
        f"SELECT * FROM ({LISTING}) y WHERE state <> 'delivered' OR (at >= %s AND at < %s) "
        "ORDER BY state = 'delivered', due NULLS LAST, at", between(start, end),
    ).fetchall()


class Step(BaseModel):
    kind: Literal["sent", "delivered", "came_back"]
    person: Annotated[str, Field(max_length=120)] = ""
    note: Note = ""
    collected: Payment | None = None  # money taken at the door


@router.post("/api/deliveries/{document_id}/steps", status_code=204)
def add_step(document_id: UUID, body: Step, caller: Edit):
    take_step(caller, document_id, body)


def take_step(caller: Caller, document_id: UUID, body: Step) -> None:
    lock(caller, document_id)
    found = caller.db.execute(
        f"SELECT y.*, d.store_id FROM ({LISTING}) y JOIN documents d ON d.id = y.id "
        "WHERE y.id = %s", (document_id,),
    ).fetchone()
    if not found:
        raise HTTPException(404, "No such delivery")
    if found["state"] == body.kind:
        return
    if found["state"] == "delivered":
        raise HTTPException(409, "This was already delivered")
    if body.collected:
        if body.kind != "delivered" or not found["party_id"]:
            raise HTTPException(422, "Money is collected from a customer when it is delivered")
        if body.collected.amount > found["to_collect"]:
            raise HTTPException(422, "This is more than the bill still needs")
        note = f"At the door for {found['number']}"
        entry = add_entry(caller, found["party_id"], -body.collected.amount, "payment", note=note)
        record(caller, found["store_id"], body.collected.method, body.collected.amount,
               "customer_payment", note=note, party_entry_id=entry)
    caller.db.execute(
        "INSERT INTO delivery_events (business_id, document_id, kind, person, note, user_id) "
        "VALUES (%s, %s, %s, %s, %s, %s)",
        (caller.business_id, document_id, body.kind,
         body.person.strip() or found["person"] or "", body.note, caller.user_id),
    )
