"""Writing stock movements, what stock costs, and batches with their expiry dates.

Stock is worth its average cost. Goods that come in at another cost move the average.
Goods that leave do not, except back to the supplier at the cost they came in at.

An item with batches keeps its stock per batch. When nobody says which batch goods
came from, the one that expires first goes first. Goods that come back go to the
batches they left from.

Tablets sold loose are a fraction of a strip, which thousandths cannot always hold: one
of fifteen is 0.0667. So a batch of strips always settles on a whole number of tablets.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, StringConstraints

from app import approvals
from app.core import Caller, every_store, lock, needs, today, update
from app.fields import Paise
from app.taxes import divide, rupees

router = APIRouter()

# What an item costs on average, in whole paise. Items without stock movements may have none.
AVERAGE = "round(coalesce(i.avg_cost, i.cost))::bigint"
# Goods that left one store and have not reached the other. No store's total has them.
UNDERWAY = (
    "SELECT l.item_id, l.qty FROM transfer_lines l JOIN transfers t ON t.id = l.transfer_id "
    "WHERE NOT EXISTS (SELECT FROM transfer_receipts r WHERE r.transfer_id = t.id)"
)

KIT_PARTS = (
    "SELECT r.item_id AS kit, (x ->> 'item_id')::uuid AS item_id, (x ->> 'qty')::bigint AS qty "
    "FROM recipes r CROSS JOIN LATERAL jsonb_array_elements(r.lines) x WHERE r.kind = 'kit' AND r.active"
)
# Goods that customers ordered and that are kept for them, for each item. A kit keeps its parts.
HELD = (
    "SELECT h.order_id, h.store_id, coalesce(k.item_id, h.item_id) AS item_id, "
    "  (h.qty * coalesce(k.qty, 1000) / 1000)::bigint AS qty FROM ("
    "SELECT o.id AS order_id, o.store_id, l.item_id, greatest(sum(l.qty + l.free) - coalesce((SELECT sum(x.qty + x.free) "
    "  FROM documents d JOIN document_lines x ON x.document_id = d.id "
    "  WHERE x.item_id = l.item_id AND d.sale_order_id = o.id AND d.kind = 'sale'), 0), 0)::bigint AS qty "
    "FROM sale_orders o JOIN sale_order_lines l ON l.order_id = o.id WHERE o.hold AND o.kind = 'order' "
    "AND NOT EXISTS (SELECT FROM sale_order_ends e WHERE e.order_id = o.id) "
    "GROUP BY o.id, l.item_id"
    f") h LEFT JOIN ({KIT_PARTS}) k ON k.kit = h.item_id"
)

ON_HAND = (
    "SELECT coalesce(sum(qty), 0)::bigint AS n FROM (SELECT item_id, qty FROM stock_totals "
    f"UNION ALL {UNDERWAY}) x WHERE item_id = %s"
)

BatchNumber = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)
]


@dataclass
class Move:
    item_id: UUID
    qty: int
    batch: UUID | None = None
    id: UUID | None = None  # of the movement, to recognise a repeat
    line: int | None = None  # of the document that moved it
    cost: int | None = None  # of one unit, when it differs from the average


def enter(
    caller: Caller, store: UUID, kind: str, moves: list[Move], back_from: UUID | None = None, **more
) -> None:
    """Write movements. back_from is the bill or transfer that these goods return from."""
    lock(caller, "stock", shared=True)  # Only waits for a counter that sends many bills at once.
    items = {
        row["id"]: row for row in caller.db.execute(
            "SELECT id, tracks_batches, cost, avg_cost, pack FROM items "
            "WHERE NOT is_service AND id = ANY(%s)", ([move.item_id for move in moves],),
        )
    }
    moves = [move for move in moves if move.item_id in items]
    if any(move.cost is not None for move in moves):
        average(caller, moves, items)
    tracked = {one["id"] for one in items.values() if one["tracks_batches"]}
    rows, taken, settled = [], {}, {}
    for move in moves:
        if move.item_id not in tracked or move.batch:
            pieces = [(move.batch if move.item_id in tracked else None, move.qty)]
        else:
            pieces = split(caller, store, move, back_from, taken)
        if (pack := items[move.item_id]["pack"]) > 1:
            pieces = whole_tablets(caller, store, move.item_id, pack, pieces, settled)
        for place, (batch, qty) in enumerate(pieces):
            if qty:
                rows.append({
                    "id": move.id if move.id and place == 0 else uuid4(),
                    "business_id": caller.business_id, "store_id": store, "item_id": move.item_id,
                    "qty": qty, "kind": kind, "batch_id": batch, "line": move.line, "cost": items[move.item_id]["cost"],
                    "avg_cost": items[move.item_id]["avg_cost"],
                    "user_id": caller.user_id,
                    **more,
                })
    if not rows:
        return
    # Everyone changes the running totals in the same order, so nobody waits in a circle.
    rows.sort(key=lambda row: (row["item_id"], str(row["batch_id"])))
    columns = list(rows[0])
    with caller.db.cursor() as cursor:
        cursor.executemany(
            f"INSERT INTO stock_moves ({', '.join(columns)}) "
            f"VALUES ({', '.join(['%s'] * len(columns))})",
            [[row[column] for column in columns] for row in rows],
        )


def average(caller: Caller, moves: list[Move], items: dict[UUID, dict]) -> None:
    """Work out the new average cost of these items, and put it in items and the database."""
    ids = sorted({move.item_id for move in moves if move.cost is not None})
    for row in caller.db.execute(  # Two purchases of an item at once take turns here.
        "SELECT id, avg_cost FROM items WHERE id = ANY(%s) ORDER BY id FOR UPDATE", (ids,)
    ).fetchall():
        items[row["id"]]["avg_cost"] = row["avg_cost"]
    with every_store(caller):
        have = {
            row["item_id"]: row["qty"] for row in caller.db.execute(
                "SELECT item_id, sum(qty)::bigint AS qty FROM (SELECT item_id, qty FROM stock_totals "
                f"UNION ALL {UNDERWAY}) x WHERE item_id = ANY(%s) GROUP BY item_id", (ids,),
            )
        }
    for move in moves:
        if move.cost is None:
            continue
        old, before = items[move.item_id]["avg_cost"], have.get(move.item_id, 0)
        after = have[move.item_id] = before + move.qty
        if before <= 0 or old is None:
            new = Decimal(move.cost) if move.qty > 0 else old
        elif after > 0:
            new = (before * old + move.qty * move.cost) / after
        else:
            new = old
        if new is not None and new >= 0:
            items[move.item_id]["avg_cost"] = new
    with caller.db.cursor() as cursor:
        cursor.executemany(
            "UPDATE items SET avg_cost = %(new)s WHERE id = %(id)s AND avg_cost IS DISTINCT FROM %(new)s",
            [{"id": one, "new": items[one]["avg_cost"]} for one in ids],
        )


def settle_receipt(caller: Caller, item_id: UUID, came: int, value: int | None, billed: int, price: int) -> None:
    """value and price are cost times quantity. The bill for goods that are in stock already says what they really cost. Only what is
    left of them changes the average, and only what is more or fewer than came moves it."""
    item = caller.db.execute("SELECT avg_cost FROM items WHERE id = %s FOR UPDATE", (item_id,)).fetchone()
    with every_store(caller):  # The receipt has just been taken out, and the bill is not in yet.
        have = caller.db.execute(ON_HAND, (item_id,)).fetchone()["n"] + came
    old = item["avg_cost"]
    expected = Decimal(value) / came if value is not None else old
    real, more, after = Decimal(price) / billed, billed - came, have + billed - came
    if old is None or expected is None or have <= 0:
        new = real if after > 0 or old is None else old
    elif after > 0:
        left = min(came, billed, have)
        new = (have * old + left * (real - expected) + more * (real if more > 0 else expected)) / after
    else:
        new = old
    if new >= 0 and new != old:
        caller.db.execute("UPDATE items SET avg_cost = %s WHERE id = %s", (new, item_id))


def raise_cost(
    caller: Caller, store: UUID, item_id: UUID, qty: int, amount: int, bought_at: int | None, **more
) -> int:
    """Add an amount to what this many of an item cost, as far as they are still in stock. Returns how much went into stock."""
    item = caller.db.execute("SELECT cost, avg_cost FROM items WHERE id = %s FOR UPDATE", (item_id,)).fetchone()
    with every_store(caller):
        have = caller.db.execute(ON_HAND, (item_id,)).fetchone()["n"]
    if item["cost"] is not None and item["cost"] == bought_at:  # The next order will need the freight as well.
        item["cost"] += divide(amount * 1000, qty)
    if item["avg_cost"] is not None and have > 0:
        item["avg_cost"] += Decimal(amount * 1000) / qty * min(have, qty) / have
    caller.db.execute("UPDATE items SET cost = %s, avg_cost = %s WHERE id = %s", (item["cost"], item["avg_cost"], item_id))
    values = {"business_id": caller.business_id, "store_id": store, "item_id": item_id, "qty": 0, "kind": "cost",
              "cost": item["cost"], "avg_cost": item["avg_cost"], "user_id": caller.user_id, **more}
    caller.db.execute(
        f"INSERT INTO stock_moves ({', '.join(values)}) VALUES ({', '.join(['%s'] * len(values))})", list(values.values()))
    return divide(amount * max(min(have, qty), 0), qty) if item["avg_cost"] is not None else 0


CRUMBS = 3  # thousandths. The smallest tablet, one of a hundred in a strip, is ten.


def whole_tablets(
    caller: Caller, store: UUID, item_id: UUID, pack: int, pieces: list, settled: dict
) -> list:
    """Move a hair more or less, so that what stays in each batch is a whole number of
    tablets. settled holds what earlier lines of the same document left."""
    if len(pieces) > 1 and abs(pieces[-1][1]) <= CRUMBS:  # Only rounding was left over.
        pieces = [*pieces[:-2], (pieces[-2][0], pieces[-2][1] + pieces[-1][1])]
    result = []
    for batch, qty in pieces:
        key = (item_id, batch)
        if key not in settled:
            settled[key] = caller.db.execute(
                "SELECT coalesce(sum(qty), 0)::bigint AS n FROM stock_totals WHERE item_id = %s "
                "AND store_id = %s AND batch_id IS NOT DISTINCT FROM %s", (item_id, store, batch),
            ).fetchone()["n"]
        after = settled[key] + qty
        sign = 1 if after >= 0 else -1
        nearest = sign * divide(divide(abs(after) * pack, 1000) * 1000, pack)
        if abs(nearest - after) <= CRUMBS:
            after = nearest
        result.append((batch, after - settled[key]))
        settled[key] = after
    return result


def split(caller: Caller, store: UUID, move: Move, back_from: UUID | None, taken: dict) -> list:
    """Share a quantity out over batches. taken holds what earlier lines of the same
    document already used, because their movements are not saved yet."""
    sign = 1 if move.qty > 0 else -1
    if back_from:
        # What left with the original, less what has come back since.
        with every_store(caller):
            have = caller.db.execute(
                "SELECT batch_id, (-%s * sum(qty))::bigint AS qty, bool_or(line IS NULL) AS any_line "
                "FROM stock_moves "
                "WHERE item_id = %s AND (document_id = %s OR transfer_id = %s OR document_id IN "
                "  (SELECT id FROM documents WHERE original_id = %s) OR receipt_id = %s) "
                "  AND (%s::integer IS NULL OR line IS NULL OR line = %s) "
                "GROUP BY batch_id ORDER BY batch_id",
                (sign, move.item_id, back_from, back_from, back_from, back_from, move.line, move.line),
            ).fetchall()
    elif sign > 0:
        return [(None, move.qty)]
    else:
        have = caller.db.execute(
            "SELECT m.batch_id, sum(m.qty)::bigint AS qty FROM stock_totals m "
            "LEFT JOIN batches b ON b.id = m.batch_id WHERE m.item_id = %s AND m.store_id = %s "
            "GROUP BY m.batch_id, b.expires, b.stopped "
            "ORDER BY b.stopped IS TRUE, b.expires < %s, b.expires IS NULL, b.expires, m.batch_id",
            (move.item_id, store, today()),
        ).fetchall()
    left, pieces = abs(move.qty), []
    for row in have:
        key = (move.item_id, row["batch_id"], move.line if back_from and not row["any_line"] else None)
        some = min(left, max(row["qty"] - taken.get(key, 0), 0))
        if some:
            taken[key] = taken.get(key, 0) + some
            pieces.append((row["batch_id"], sign * some))
            left -= some
    if left:
        pieces.append((None, sign * left))
    return pieces


# What of an item can be used in a store: neither expired nor stopped.
USABLE = (
    "SELECT t.item_id, coalesce(sum(t.qty), 0)::bigint AS qty, min(b.expires) AS expires FROM stock_totals t "
    "LEFT JOIN batches b ON b.id = t.batch_id WHERE t.store_id = %s AND t.item_id = ANY(%s) AND t.qty <> 0 "
    "AND NOT coalesce(b.stopped OR b.expires < (now() AT TIME ZONE 'Asia/Kolkata')::date, false) GROUP BY t.item_id"
)


def own_batch(item: dict, batch: "NewBatch | None", never_after: date | None = None) -> "NewBatch | None":
    """The batch of something made or packed here. With a shelf life it gets a number and an
    expiry date by itself, and never lasts longer than the goods it was packed from."""
    if not item["tracks_batches"]:
        return None
    if item["shelf_days"] and not (batch and batch.expires):
        until = today() + timedelta(days=item["shelf_days"])
        batch = NewBatch(number=batch.number if batch else f"M{today():%y%m%d}", expires=min(until, never_after or until))
    return batch


def limits(caller: Caller) -> dict:
    return caller.db.execute("SELECT correction_limit, price_cut_limit FROM businesses").fetchone()


def approve_loss(caller: Caller, kind: str, body: BaseModel, worth: int, text: str, store: UUID,
                 reason: str = "", target: UUID | None = None) -> None:
    """Goods that just disappear need a second person from the owner's limit on. They are
    counted at the selling price, which everyone in the shop knows."""
    limit = limits(caller)["correction_limit"]
    if limit is not None and worth > limit:
        text = f"{text}, worth {rupees(worth)}" + (f". Reason: {reason}" if reason else "")
        approvals.require(caller, kind, body, text, worth, target, store)


def approve_cuts(caller: Caller, kind: str | None, body: BaseModel | None, changes: list[tuple[str, int, int]],
                 target: UUID | None = None) -> None:
    """The same for prices, given as name, old and new. An import (no kind) is a file, which
    cannot wait for an approval."""
    limit = limits(caller)["price_cut_limit"]
    if limit is None or caller.can(approvals.SAY_YES):
        return
    deep = [(name, old, new) for name, old, new in changes if new * 100 < old * (100 - limit)]
    if not deep:
        return
    if not kind:
        raise HTTPException(403, f"This cuts {len(deep)} prices by more than {limit}%, the first is {deep[0][0]}. "
                                 "Someone who may approve that has to import the file.")
    shown = "; ".join(f"{name} from {rupees(old)} to {rupees(new)}" for name, old, new in deep[:5])
    more = f"; and {len(deep) - 5} more" if len(deep) > 5 else ""
    approvals.require(caller, kind, body, f"Lower the price of {shown}{more}",
                      sum(old - new for _, old, new in deep), target)


class NewBatch(BaseModel):
    number: BatchNumber
    expires: date | None = None


def batch_for(caller: Caller, item_id: UUID, batch: NewBatch, price: int, mrp: int | None) -> UUID:
    """The batch with this number, made now if it is new."""
    old = caller.db.execute(
        "SELECT id, expires FROM batches WHERE item_id = %s AND lower(number) = lower(%s)",
        (item_id, batch.number),
    ).fetchone()
    if old:
        if batch.expires and old["expires"] and batch.expires != old["expires"]:
            raise HTTPException(
                409, f"Batch {batch.number} is already entered with the expiry date "
                f"{old['expires']:%d-%m-%Y}",
            )
        return old["id"]
    return caller.db.execute(
        "INSERT INTO batches (business_id, item_id, number, expires, price, mrp) "
        "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
        (caller.business_id, item_id, batch.number, batch.expires, price, mrp),
    ).fetchone()["id"]


def batches_in_stock(caller: Caller) -> list[dict]:
    """The batches that a counter can sell from, first to expire first."""
    return caller.db.execute(
        "SELECT b.id, b.item_id, b.number, b.expires, b.price, b.mrp, sum(m.qty)::bigint AS qty "
        "FROM batches b JOIN stock_totals m ON m.batch_id = b.id JOIN items i ON i.id = b.item_id "
        "WHERE i.active AND i.tracks_batches AND NOT b.stopped GROUP BY b.id HAVING sum(m.qty) > 0 "
        "ORDER BY b.item_id, b.expires NULLS LAST, b.created_at"
    ).fetchall()


@router.get("/api/batches")
def batches(caller: Annotated[Caller, needs("stock.batches.view")]):
    """Batches in stock, or below zero, with what they are worth."""
    rows = caller.db.execute(
        "SELECT b.id, b.item_id, i.name AS item, i.unit, i.barcode, b.number, b.expires, b.stopped, b.price, "
        f"      b.mrp, {AVERAGE} AS cost, i.pack, coalesce(sum(m.qty), 0)::bigint AS qty, "
        "       d.id AS purchase_id, d.number AS purchase, coalesce(d.party_name, '') AS supplier "
        "FROM batches b JOIN items i ON i.id = b.item_id LEFT JOIN stock_totals m ON m.batch_id = b.id "
        # Who sold it to the shop, for giving expired goods back.
        "LEFT JOIN LATERAL (SELECT d.id, d.number, d.party_name FROM stock_moves p "
        "  JOIN documents d ON d.id = p.document_id WHERE p.batch_id = b.id AND p.kind = 'purchase' "
        "  ORDER BY p.at DESC LIMIT 1) d ON true "
        "GROUP BY b.id, i.id, d.id, d.number, d.party_name HAVING coalesce(sum(m.qty), 0) <> 0 "
        "ORDER BY b.expires NULLS LAST, i.name"
    ).fetchall()
    for row in rows:
        cost = row.pop("cost")
        if not caller.can("purchases.bills.view"):
            del row["purchase_id"], row["purchase"], row["supplier"]
        if caller.can("items.cost.view"):
            row["value"] = None if cost is None else round(max(row["qty"], 0) * cost / 1000)
    return rows


@router.get("/api/batches/{batch_id}/sales")
def batch_sales(batch_id: UUID, caller: Annotated[Caller, needs("stock.batches.view")]):
    """Who bought from a batch, for calling goods back, also inside something that the shop made or
    packed from it. Returned goods are taken off."""
    rows = caller.db.execute(
        "WITH RECURSIVE inside AS (SELECT %s::uuid AS id UNION SELECT o.batch_id FROM inside i "
        "  JOIN stock_moves u ON u.batch_id = i.id AND u.qty < 0 AND u.work_id IS NOT NULL "
        "  JOIN stock_moves o ON o.work_id = u.work_id AND o.qty > 0 AND o.batch_id IS NOT NULL "
        "  WHERE NOT EXISTS (SELECT FROM work_undone w WHERE w.work_id = u.work_id)) "
        "SELECT b.id, b.number, b.at, b.party_name AS customer, coalesce(p.phone, r.phone, '') AS phone, s.name AS store, "
        "  (-sum(m.qty))::bigint AS qty, string_agg(DISTINCT v.name || ', ' || t.number, '; ') FILTER (WHERE t.id <> %s) AS made_into "
        "FROM stock_moves m JOIN batches t ON t.id = m.batch_id JOIN items v ON v.id = t.item_id JOIN documents d ON d.id = m.document_id "
        "JOIN documents b ON b.id = coalesce(d.original_id, d.id) JOIN stores s ON s.id = b.store_id "
        "LEFT JOIN parties p ON p.id = b.party_id LEFT JOIN prescriptions r ON r.document_id = b.id "
        "WHERE m.batch_id IN (SELECT id FROM inside) AND m.kind IN ('sale', 'sale_return') "
        "GROUP BY b.id, p.phone, r.phone, s.name HAVING sum(m.qty) < 0 ORDER BY b.at DESC LIMIT 5000", (batch_id, batch_id)).fetchall()
    if not caller.can("customers.list.view"):
        for row in rows:
            row["customer"] = row["phone"] = ""
    return rows


class BatchEdit(BaseModel):
    number: BatchNumber = None
    stopped: bool = None  # not sold any more, such as one that the maker calls back
    expires: date | None = None
    price: Paise | None = None
    mrp: Paise | None = None


@router.patch("/api/batches/{batch_id}", status_code=204)
@approvals.guarded("batch", "stock.batches.edit", "batch_id")
def edit_batch(
    batch_id: UUID, body: BatchEdit, caller: Annotated[Caller, needs("stock.batches.edit")]
):
    row = caller.db.execute(
        "SELECT i.name, b.number, i.price AS usual, coalesce(b.price, i.price) AS price "
        "FROM batches b JOIN items i ON i.id = b.item_id WHERE b.id = %s", (batch_id,)).fetchone()
    if row and "price" in body.model_fields_set:
        new = row["usual"] if body.price is None else body.price
        approve_cuts(caller, "batch", body, [(f"{row['name']}, batch {row['number']}", row["price"], new)], batch_id)
    try:
        update(caller, "batches", batch_id, body)
    except UniqueViolation:
        raise HTTPException(409, "This item already has a batch with this number") from None


