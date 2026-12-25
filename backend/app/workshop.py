"""Things that customers leave with the shop: repairs, and clothes to alter.

The parts and the work are ordinary items, so the bill is made at the counter like any other.
"""

import json
from datetime import UTC, date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from psycopg.errors import ForeignKeyViolation
from pydantic import BaseModel, Field, StringConstraints

from app.core import Caller, every_store, lock, needs, one_store
from app.documents import next_number
from app.fields import Name, Note, Paise, Phone, Qty

router = APIRouter()

See = Annotated[Caller, needs("services.workshop.view")]
Edit = Annotated[Caller, needs("services.workshop.edit")]
State = Literal["received", "working", "waiting", "sent", "ready", "given_back", "cancelled"]
Short = Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)]
OVER = "('given_back', 'cancelled')"


class WorkLine(BaseModel):
    item_id: UUID
    qty: Qty
    price: Paise


class Details(BaseModel):
    party_id: UUID | None = None
    party_name: Name
    phone: Phone = ""
    thing: Name
    serial: Short = ""
    wanted: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] = ""
    measures: Annotated[list[tuple[Short, Short]], Field(max_length=40)] = []
    promised: date | None = None
    estimate: Paise | None = None
    lines: Annotated[list[WorkLine], Field(max_length=100)] = []


class NewWork(Details):
    id: UUID
    kind: Literal["repair", "alteration"]


ORDERS = (
    "SELECT w.*, x.state, x.at AS since, s.name AS store, u.name AS made_by FROM work_orders w "
    "JOIN LATERAL (SELECT state, at FROM work_steps WHERE order_id = w.id ORDER BY seq DESC LIMIT 1) x ON true "
    "JOIN stores s ON s.id = w.store_id JOIN users u ON u.id = w.user_id "
)


def values_of(body: Details) -> dict:
    values = body.model_dump(mode="json", exclude={"id", "kind"})
    return values | {key: json.dumps(values[key]) for key in ("measures", "lines")}


def check_lines(caller: Caller, body: Details) -> None:
    ids = {line.item_id for line in body.lines}
    if caller.db.execute("SELECT count(*) AS n FROM items WHERE id = ANY(%s)", (list(ids),)).fetchone()["n"] < len(ids):
        raise HTTPException(404, "No such item")


@router.get("/api/workshop")
def work(caller: See, over: bool = False):
    """What is here now, the earliest promise first. With over, the last 300 that are finished."""
    return caller.db.execute(
        ORDERS + (f"WHERE x.state IN {OVER} ORDER BY x.at DESC LIMIT 300" if over
                  else f"WHERE x.state NOT IN {OVER} ORDER BY w.promised NULLS LAST, w.at")
    ).fetchall()


@router.get("/api/workshop/{order_id}")
def one(order_id: UUID, caller: See):
    found = caller.db.execute(ORDERS + "WHERE w.id = %s", (order_id,)).fetchone()
    if not found:
        raise HTTPException(404, "Not found")
    found["steps"] = caller.db.execute(
        "SELECT x.state, x.note, x.at, u.name AS by FROM work_steps x JOIN users u ON u.id = x.user_id "
        "WHERE x.order_id = %s ORDER BY x.seq", (order_id,),
    ).fetchall()
    return found


@router.post("/api/workshop", status_code=201)
def take_in(body: NewWork, caller: Edit):
    lock(caller, body.id)
    with every_store(caller):
        done = caller.db.execute("SELECT id, number FROM work_orders WHERE id = %s", (body.id,)).fetchone()
    if done:
        return done
    check_lines(caller, body)
    number = next_number(caller, "RP" if body.kind == "repair" else "AL", datetime.now(UTC))
    values = values_of(body) | {
        "id": body.id, "kind": body.kind, "number": number, "business_id": caller.business_id,
        "store_id": one_store(caller), "user_id": caller.user_id,
    }
    try:
        caller.db.execute(
            f"INSERT INTO work_orders ({', '.join(values)}) VALUES ({', '.join(['%s'] * len(values))})",
            list(values.values()),
        )
    except ForeignKeyViolation:
        raise HTTPException(404, "No such customer") from None
    add_step(caller, body.id, "received", "")
    return {"id": body.id, "number": number}


@router.put("/api/workshop/{order_id}", status_code=204)
def change(order_id: UUID, body: Details, caller: Edit):
    check_lines(caller, body)
    values = values_of(body)
    try:
        done = caller.db.execute(
            f"UPDATE work_orders SET {', '.join(f'{name} = %s' for name in values)} WHERE id = %s",
            (*values.values(), order_id),
        )
    except ForeignKeyViolation:
        raise HTTPException(404, "No such customer") from None
    if not done.rowcount:
        raise HTTPException(404, "Not found")


class Step(BaseModel):
    state: State
    note: Note = ""


def add_step(caller: Caller, order_id: UUID, state: str, note: str) -> None:
    caller.db.execute(
        "INSERT INTO work_steps (business_id, order_id, state, note, user_id) VALUES (%s, %s, %s, %s, %s)",
        (caller.business_id, order_id, state, note, caller.user_id),
    )


@router.post("/api/workshop/{order_id}/steps", status_code=204)
def step(order_id: UUID, body: Step, caller: Edit):
    if not caller.db.execute("SELECT 1 FROM work_orders WHERE id = %s", (order_id,)).fetchone():
        raise HTTPException(404, "Not found")
    add_step(caller, order_id, body.state, body.note)
