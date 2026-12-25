"""Bulk goods packed into packets, such as a 50 kg sack of sugar into bags of 1 kg."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.core import Caller, every_store, lock, needs, one_store
from app.fields import Qty
from app.stock import USABLE, Move, NewBatch, batch_for, enter, own_batch
from app.undo import NOT_UNDONE, undo

router = APIRouter()

See = Annotated[Caller, needs("stock.adjustments.view")]
Edit = Annotated[Caller, needs("stock.adjustments.edit")]


class Repack(BaseModel):
    id: UUID
    from_item: UUID
    from_qty: Qty  # what was used up, with what was spilled
    to_item: UUID
    to_qty: Qty
    batch: NewBatch | None = None  # of the packets


@router.get("/api/repacks")
def repacks(caller: See):
    return caller.db.execute(
        "SELECT r.id, r.at, r.from_item, r.from_qty, r.to_item, r.to_qty, f.name AS from_name, f.unit AS from_unit, "
        "  t.name AS to_name, t.unit AS to_unit, u.name AS by, s.name AS store, "
        f"  NOT {NOT_UNDONE.format('r')} AS undone FROM repacks r "
        "JOIN items f ON f.id = r.from_item JOIN items t ON t.id = r.to_item JOIN users u ON u.id = r.user_id "
        "JOIN stores s ON s.id = r.store_id ORDER BY r.at DESC LIMIT 300"
    ).fetchall()


@router.post("/api/repacks", status_code=204)
def repack(body: Repack, caller: Edit):
    """The packets cost what went into them, so nothing is won or lost in the books."""
    lock(caller, body.id)
    with every_store(caller):
        if caller.db.execute("SELECT 1 FROM repacks WHERE id = %s", (body.id,)).fetchone():
            return
    if body.from_item == body.to_item:
        raise HTTPException(422, "Choose two different items")
    store = one_store(caller)
    items = {row["id"]: row for row in caller.db.execute(
        "SELECT id, name, price, mrp, is_service, tracks_batches, tracks_serials, shelf_days, coalesce(avg_cost, cost) AS cost "
        "FROM items WHERE id = ANY(%s) ORDER BY id FOR UPDATE", ([body.from_item, body.to_item],))}
    if len(items) < 2:
        raise HTTPException(404, "No such item")
    if any(one["is_service"] or one["tracks_serials"] for one in items.values()):
        raise HTTPException(422, "Services and goods with serial numbers cannot be repacked")
    bulk, packet = items[body.from_item], items[body.to_item]
    usable = caller.db.execute(USABLE, (store, [body.from_item])).fetchone() or {"qty": 0, "expires": None}
    if usable["qty"] < body.from_qty:
        raise HTTPException(409, f"Only {usable['qty'] / 1000:g} of {bulk['name']} is in stock and still good")
    batch = own_batch(packet, body.batch, usable["expires"])
    if batch:
        batch = batch_for(caller, body.to_item, batch, packet["price"], packet["mrp"])
    caller.db.execute(
        "INSERT INTO repacks (id, business_id, store_id, from_item, from_qty, to_item, to_qty, user_id) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
        (body.id, caller.business_id, store, body.from_item, body.from_qty, body.to_item, body.to_qty, caller.user_id),
    )
    enter(caller, store, "repack", [Move(body.from_item, -body.from_qty)], note=f"Packed as {packet['name']}"[:300], work_id=body.id)
    cost = None if bulk["cost"] is None else round(bulk["cost"] * body.from_qty / body.to_qty)
    if cost is not None:
        caller.db.execute("UPDATE items SET cost = %s WHERE id = %s AND cost IS DISTINCT FROM %s", (cost, body.to_item, cost))
    enter(caller, store, "repack", [Move(body.to_item, body.to_qty, batch, cost=cost)], note=f"Packed from {bulk['name']}"[:300], work_id=body.id)


@router.post("/api/repacks/{repack_id}/undo", status_code=204)
def undo_repack(repack_id: UUID, caller: Edit):
    found = caller.db.execute("SELECT to_item FROM repacks WHERE id = %s", (repack_id,)).fetchone()
    if not found:
        raise HTTPException(404, "Not found")
    undo(caller, repack_id, found["to_item"], "repack")
