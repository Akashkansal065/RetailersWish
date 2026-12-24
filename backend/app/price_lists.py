"""Price lists: groups of customers who pay less, all round or on some items."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, Field

from app.core import Caller, lock, needs, update
from app.fields import Name, Paise

router = APIRouter()

See = Annotated[Caller, needs("customers.prices.view")]
Edit = Annotated[Caller, needs("customers.prices.edit")]
Less = Annotated[int, Field(ge=0, le=10000)]
Base = Literal["price", "wholesale"]


class NewList(BaseModel):
    id: UUID
    name: Name
    base: Base = "price"
    less_bp: Less = 0


class ListEdit(BaseModel):
    name: Name = None
    base: Base = None
    less_bp: Less = None
    active: bool = None


def price_lists(caller: Caller, active_only: bool = False) -> list[dict]:
    """Each list with the prices set on it, by item."""
    return caller.db.execute(
        "SELECT l.id, l.name, l.base, l.less_bp, l.active, coalesce((SELECT json_object_agg("
        "  i.item_id, i.price) FROM price_list_items i WHERE i.list_id = l.id), '{}') AS items "
        "FROM price_lists l WHERE l.active OR NOT %s ORDER BY l.name", (active_only,),
    ).fetchall()


@router.get("/api/price-lists")
def all_lists(caller: Annotated[Caller, needs("customers.prices.view", "customers.limits.edit")]):
    return price_lists(caller)


@router.post("/api/price-lists", status_code=204)
def add_list(body: NewList, caller: Edit):
    lock(caller, body.id)
    if caller.db.execute("SELECT 1 FROM price_lists WHERE id = %s", (body.id,)).fetchone():
        return
    try:
        caller.db.execute(
            "INSERT INTO price_lists (id, business_id, name, base, less_bp) VALUES (%s, %s, %s, %s, %s)",
            (body.id, caller.business_id, body.name, body.base, body.less_bp),
        )
    except UniqueViolation:
        raise HTTPException(409, "Another price list has this name") from None


@router.patch("/api/price-lists/{list_id}", status_code=204)
def edit_list(list_id: UUID, body: ListEdit, caller: Edit):
    try:
        update(caller, "price_lists", list_id, body)
    except UniqueViolation:
        raise HTTPException(409, "Another price list has this name") from None


class ItemPrice(BaseModel):
    price: Paise | None  # None goes back to what the list takes off


@router.post("/api/price-lists/{list_id}/items/{item_id}", status_code=204)
def set_price(list_id: UUID, item_id: UUID, body: ItemPrice, caller: Edit):
    if not caller.db.execute("SELECT 1 FROM price_lists WHERE id = %s", (list_id,)).fetchone():
        raise HTTPException(404, "No such price list")
    if not caller.db.execute("SELECT 1 FROM items WHERE id = %s", (item_id,)).fetchone():
        raise HTTPException(404, "No such item")
    if body.price is None:
        caller.db.execute(
            "DELETE FROM price_list_items WHERE list_id = %s AND item_id = %s", (list_id, item_id)
        )
        return
    caller.db.execute(
        "INSERT INTO price_list_items (business_id, list_id, item_id, price) VALUES (%s, %s, %s, %s) "
        "ON CONFLICT (business_id, list_id, item_id) DO UPDATE SET price = excluded.price",
        (caller.business_id, list_id, item_id, body.price),
    )
