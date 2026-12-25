"""Asking several suppliers what the same goods cost, to order where they are cheapest."""

import json
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core import Caller, needs
from app.fields import Note, Paise, Qty
from app.parties import find_party

router = APIRouter()

See = Annotated[Caller, needs("purchases.orders.view")]
Edit = Annotated[Caller, needs("purchases.orders.edit")]


class AskLine(BaseModel):
    item_id: UUID
    qty: Qty


class NewAsk(BaseModel):
    id: UUID
    lines: Annotated[list[AskLine], Field(min_length=1, max_length=200)]
    note: Note = ""


class Answer(BaseModel):
    supplier_id: UUID
    prices: Annotated[dict[UUID, Paise], Field(max_length=200)]  # of one unit before GST. An empty one takes the answer back.


@router.get("/api/price-asks")
def asks(caller: See):
    return caller.db.execute(
        "SELECT p.id, p.at, p.lines, p.answers, p.note, p.closed, u.name AS by FROM price_asks p JOIN users u ON u.id = p.user_id "
        "ORDER BY p.closed, p.at DESC LIMIT 100").fetchall()


@router.post("/api/price-asks", status_code=204)
def add_ask(body: NewAsk, caller: Edit):
    names = {row["id"]: row for row in caller.db.execute(
        "SELECT id, name, unit FROM items WHERE id = ANY(%s)", ([one.item_id for one in body.lines],))}
    if len(names) < len(body.lines):
        raise HTTPException(422, "An item is unknown or listed twice")
    caller.db.execute(
        "INSERT INTO price_asks (id, business_id, lines, note, user_id) VALUES (%s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
        (body.id, caller.business_id, json.dumps([
            {"item_id": str(one.item_id), "name": names[one.item_id]["name"], "unit": names[one.item_id]["unit"], "qty": one.qty}
            for one in body.lines]), body.note, caller.user_id))


@router.post("/api/price-asks/{ask_id}/answers", status_code=204)
def answer(ask_id: UUID, body: Answer, caller: Edit):
    found = caller.db.execute("SELECT lines, answers, closed FROM price_asks WHERE id = %s FOR UPDATE", (ask_id,)).fetchone()
    if not found:
        raise HTTPException(404, "Not found")
    if found["closed"]:
        raise HTTPException(409, "This was closed already")
    if not {str(one) for one in body.prices} <= {one["item_id"] for one in found["lines"]}:
        raise HTTPException(422, "A price is for an item that was not asked for")
    supplier = find_party(caller, body.supplier_id, "supplier")
    answers = [one for one in found["answers"] if one["supplier_id"] != str(body.supplier_id)]
    if body.prices:
        answers.append({"supplier_id": str(body.supplier_id), "name": supplier["name"],
                        "prices": {str(item): price for item, price in body.prices.items()}})
    caller.db.execute("UPDATE price_asks SET answers = %s WHERE id = %s", (json.dumps(answers), ask_id))


@router.post("/api/price-asks/{ask_id}/close", status_code=204)
def close(ask_id: UUID, caller: Edit):
    if not caller.db.execute("UPDATE price_asks SET closed = true WHERE id = %s", (ask_id,)).rowcount:
        raise HTTPException(404, "Not found")
