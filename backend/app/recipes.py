"""Things made of other items. A kit, such as a gift hamper, has no stock: selling it takes its
parts, and a return brings them back. Other recipes are made beforehand, such as sweets, and
then have stock that costs what went into them."""

import json
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core import Caller, every_store, lock, needs, one_store
from app.fields import Paise, Qty
from app.stock import AVERAGE, KIT_PARTS, USABLE, Move, NewBatch, batch_for, enter, own_batch
from app.taxes import divide
from app.undo import NOT_UNDONE, undo

router = APIRouter()


class Part(BaseModel):
    item_id: UUID
    qty: Qty


Parts = Annotated[list[Part], Field(min_length=1, max_length=100)]


class Recipe(BaseModel):
    id: UUID
    kind: Literal["kit", "made"]
    makes: Qty = 1000
    lines: Parts
    other_cost: Paise = 0  # gas, labour and boxes for one making
    active: bool = True


def stored(parts: list) -> str:
    return json.dumps([{key: str(value) if key == "item_id" else value for key, value in one.items()} for one in parts])


@router.get("/api/recipes")
def recipes(caller: Annotated[Caller, needs("items.list.view")]):
    return caller.db.execute(
        "SELECT r.id, r.item_id, i.name, i.unit, r.kind, r.makes, r.lines, r.other_cost, r.active "
        "FROM recipes r JOIN items i ON i.id = r.item_id ORDER BY i.name").fetchall()


@router.put("/api/items/{item_id}/recipe", status_code=204)
def save_recipe(item_id: UUID, body: Recipe, caller: Annotated[Caller, needs("items.list.edit")]):
    lock(caller, "recipes")
    parts = {one.item_id for one in body.lines}
    items = {row["id"]: row for row in caller.db.execute(
        "SELECT i.id, i.name, i.is_service, i.tracks_serials, i.schedule, "
        "  EXISTS (SELECT FROM recipes r WHERE r.item_id = i.id AND r.kind = 'kit' AND r.active) AS kit, "
        "  EXISTS (SELECT FROM recipes r WHERE r.kind = 'kit' AND r.active AND r.lines @> "
        "    jsonb_build_array(jsonb_build_object('item_id', i.id))) AS in_kit "
        "FROM items i WHERE i.id = ANY(%s)", ([item_id, *parts],))}
    if item_id not in items or not parts <= set(items):
        raise HTTPException(404, "No such item")
    if item_id in parts or len(parts) < len(body.lines):
        raise HTTPException(422, "Each part can be listed once, and not the item itself")
    for one in parts:
        if items[one]["kit"]:
            raise HTTPException(422, f"{items[one]['name']} is a kit itself. List its parts instead.")
        if items[one]["is_service"]:
            raise HTTPException(422, f"{items[one]['name']} has no stock, so it cannot be a part")
        if items[one]["tracks_serials"] or (body.kind == "kit" and items[one]["schedule"]):
            raise HTTPException(422, f"{items[one]['name']} has serial numbers or needs a prescription, so sell it by itself")
    made = items[item_id]
    if made["tracks_serials"]:
        raise HTTPException(422, "An item with serial numbers cannot have a recipe")
    if body.kind == "kit":
        if made["in_kit"] and body.active:
            raise HTTPException(422, "This item is a part of another kit")
        with every_store(caller):
            if caller.db.execute(
                "SELECT 1 FROM stock_totals WHERE item_id = %s AND qty <> 0", (item_id,)
            ).fetchone():
                raise HTTPException(409, "A kit has no stock of its own. Correct its stock to 0 first.")
        caller.db.execute("UPDATE items SET is_service = true, tracks_batches = false WHERE id = %s", (item_id,))
    elif made["is_service"]:
        raise HTTPException(422, "This item has no stock. Turn that off first.")
    caller.db.execute(
        "INSERT INTO recipes (id, business_id, item_id, kind, makes, lines, other_cost, active) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
        "ON CONFLICT (business_id, item_id) DO UPDATE SET kind = excluded.kind, makes = excluded.makes, "
        "  lines = excluded.lines, other_cost = excluded.other_cost, active = excluded.active",
        (body.id, caller.business_id, item_id, body.kind, 1000 if body.kind == "kit" else body.makes,
         stored([one.model_dump() for one in body.lines]), 0 if body.kind == "kit" else body.other_cost, body.active))


# ---- Selling kits ----

def parts_sold(caller: Caller, lines: list, original_id: UUID | None) -> dict[int, list[tuple[UUID, int]]]:
    """What each line of a bill takes from stock, where that is not the item itself. What
    comes back is what the original bill took, even if the kit has changed since."""
    found: dict[int, list[tuple[UUID, int]]] = {}
    if original_id:
        with every_store(caller):
            rows = caller.db.execute(
                "SELECT l.line, m.item_id, -sum(m.qty)::bigint AS qty, l.qty + l.free AS sold "
                "FROM document_lines l JOIN stock_moves m ON m.document_id = l.document_id AND m.line = l.line "
                "WHERE l.document_id = %s AND m.item_id <> l.item_id GROUP BY l.line, l.qty, l.free, m.item_id",
                (original_id,)).fetchall()
        for line in lines:
            if parts := [(row["item_id"], divide(row["qty"] * (line.qty + line.free), row["sold"]))
                         for row in rows if row["line"] == line.line]:
                found[line.line] = parts
        return found
    kits: dict[UUID, list] = {}
    for row in caller.db.execute(
        KIT_PARTS + " AND r.item_id = ANY(%s) ORDER BY 2", ([line.item_id for line in lines],)
    ):
        kits.setdefault(row["kit"], []).append(row)
    for line in lines:
        if line.item_id in kits:
            found[line.line] = [
                (row["item_id"], divide(row["qty"] * (line.qty + line.free), 1000)) for row in kits[line.item_id]]
    return found


def kit_costs(caller: Caller, ids: list[UUID]) -> dict[UUID, int | None]:
    """What the parts of a kit cost now. Unknown when the cost of one part is."""
    return {row["kit"]: row["cost"] for row in caller.db.execute(
        f"SELECT k.kit, CASE WHEN bool_and({AVERAGE} IS NOT NULL) THEN round(sum(k.qty * coalesce(i.avg_cost, i.cost) / 1000.0))::bigint "
        f"END AS cost FROM ({KIT_PARTS}) k JOIN items i ON i.id = k.item_id WHERE k.kit = ANY(%s) GROUP BY k.kit", (ids,))}


# ---- Making things beforehand ----


class ByProduct(Part):
    value: Paise  # of all of it, which the main item then does not cost


class Production(BaseModel):
    id: UUID
    item_id: UUID
    qty: Qty
    lines: Parts  # what was really used, with what was spilled
    batch: NewBatch | None = None
    other_cost: Paise = 0
    by_products: Annotated[list[ByProduct], Field(max_length=20)] = []


@router.get("/api/productions")
def productions(caller: Annotated[Caller, needs("stock.adjustments.view")]):
    return caller.db.execute(
        "SELECT p.id, p.at, p.item_id, i.name, i.unit, p.qty, p.lines, p.other_cost, p.by_products, u.name AS by, s.name AS store, "
        f"  NOT {NOT_UNDONE.format('p')} AS undone "
        "FROM productions p JOIN items i ON i.id = p.item_id JOIN users u ON u.id = p.user_id "
        "JOIN stores s ON s.id = p.store_id ORDER BY p.at DESC LIMIT 300").fetchall()


@router.post("/api/productions", status_code=204)
def produce(body: Production, caller: Annotated[Caller, needs("stock.adjustments.edit")]):
    """What is made costs what went into it, so nothing is won or lost in the books. Gas and labour are
    paid as expenses. Here they only move into the value of the stock, until it is sold."""
    lock(caller, body.id)
    with every_store(caller):
        if caller.db.execute("SELECT 1 FROM productions WHERE id = %s", (body.id,)).fetchone():
            return
    store, parts = one_store(caller), {one.item_id: one.qty for one in body.lines}
    if body.item_id in parts or len(parts) < len(body.lines):
        raise HTTPException(422, "Each part can be listed once, and not the item itself")
    more = {one.item_id: one for one in body.by_products}
    if len(more) < len(body.by_products) or body.item_id in more or set(more) & set(parts):
        raise HTTPException(422, "What comes out as well can be listed once, and not as a part")
    items = {row["id"]: row for row in caller.db.execute(
        "SELECT id, name, unit, price, mrp, is_service, tracks_batches, tracks_serials, shelf_days, coalesce(avg_cost, cost) AS cost "
        "FROM items WHERE id = ANY(%s) ORDER BY id FOR UPDATE", ([body.item_id, *parts, *more],))}
    if len(items) <= len(parts) + len(more):
        raise HTTPException(404, "No such item")
    if any(one["is_service"] or one["tracks_serials"] for one in items.values()):
        raise HTTPException(422, "Services and goods with serial numbers cannot be used here")
    have = {row["item_id"]: row["qty"] for row in caller.db.execute(USABLE, (store, list(parts)))}
    for item_id, qty in parts.items():
        if have.get(item_id, 0) < qty:
            raise HTTPException(409, f"Only {have.get(item_id, 0) / 1000:g} of {items[item_id]['name']} is in stock and still good")
    made = items[body.item_id]
    if batch := own_batch(made, body.batch):
        batch = batch_for(caller, body.item_id, batch, made["price"], made["mrp"])
    caller.db.execute(
        "INSERT INTO productions (id, business_id, store_id, item_id, qty, lines, user_id, other_cost, by_products) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (body.id, caller.business_id, store, body.item_id, body.qty, stored([
            {"item_id": item_id, "name": items[item_id]["name"], "unit": items[item_id]["unit"], "qty": qty}
            for item_id, qty in parts.items()]), caller.user_id, body.other_cost, stored([
            {"item_id": item_id, "name": items[item_id]["name"], "unit": items[item_id]["unit"], "qty": one.qty, "value": one.value}
            for item_id, one in more.items()])))
    enter(caller, store, "made", [Move(item_id, -qty) for item_id, qty in parts.items()], note=f"Used for {made['name']}"[:300], work_id=body.id)
    cost = None
    if all(items[one]["cost"] is not None for one in parts):
        # Costs are for a thousand thousandths, so an amount of money counts a thousand times.
        spent = sum(items[one]["cost"] * qty for one, qty in parts.items()) + 1000 * (body.other_cost - sum(one.value for one in more.values()))
        if spent < 0:
            raise HTTPException(422, "What came out as well is worth more than everything that went in")
        cost = round(spent / body.qty)
        caller.db.execute("UPDATE items SET cost = %s WHERE id = %s AND cost IS DISTINCT FROM %s", (cost, body.item_id, cost))
    enter(caller, store, "made", [Move(body.item_id, body.qty, batch, cost=cost)], note="Made here", work_id=body.id)
    if more:
        enter(caller, store, "made", [Move(one.item_id, one.qty, cost=divide(one.value * 1000, one.qty)) for one in more.values()],
              note=f"Came out with {made['name']}"[:300], work_id=body.id)


@router.post("/api/productions/{production_id}/undo", status_code=204)
def undo_production(production_id: UUID, caller: Annotated[Caller, needs("stock.adjustments.edit")]):
    found = caller.db.execute("SELECT item_id, by_products FROM productions WHERE id = %s", (production_id,)).fetchone()
    if not found:
        raise HTTPException(404, "Not found")
    undo(caller, production_id, found["item_id"], "made",
         {UUID(one["item_id"]): divide(one["value"] * 1000, one["qty"]) for one in found["by_products"]})
