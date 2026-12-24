"""Writing stock movements, and batches with their expiry dates.

An item with batches keeps its stock per batch. When nobody says which batch goods
came from, the one that expires first goes first. Goods that come back go to the
batches they left from.
"""

from dataclasses import dataclass
from datetime import date
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, StringConstraints

from app.core import Caller, every_store, needs, today, update
from app.fields import Paise

router = APIRouter()

BatchNumber = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)
]


@dataclass
class Move:
    item_id: UUID
    qty: int
    batch: UUID | None = None
    id: UUID | None = None  # of the movement, to recognise a repeat


def enter(
    caller: Caller, store: UUID, kind: str, moves: list[Move], back_from: UUID | None = None, **more
) -> None:
    """Write movements. back_from is the bill or transfer that these goods return from."""
    services = {
        row["id"] for row in caller.db.execute(
            "SELECT id FROM items WHERE is_service AND id = ANY(%s)",
            ([move.item_id for move in moves],),
        )
    }
    moves = [move for move in moves if move.item_id not in services]
    tracked = {
        row["id"] for row in caller.db.execute(
            "SELECT id FROM items WHERE tracks_batches AND id = ANY(%s)",
            ([move.item_id for move in moves],),
        )
    }
    rows, taken = [], {}
    for move in moves:
        if move.item_id not in tracked or move.batch:
            pieces = [(move.batch if move.item_id in tracked else None, move.qty)]
        else:
            pieces = split(caller, store, move, back_from, taken)
        for place, (batch, qty) in enumerate(pieces):
            if qty:
                rows.append({
                    "id": move.id if move.id and place == 0 else uuid4(),
                    "business_id": caller.business_id, "store_id": store, "item_id": move.item_id,
                    "qty": qty, "kind": kind, "batch_id": batch, "user_id": caller.user_id,
                    **more,
                })
    if not rows:
        return
    columns = list(rows[0])
    with caller.db.cursor() as cursor:
        cursor.executemany(
            f"INSERT INTO stock_moves ({', '.join(columns)}) "
            f"VALUES ({', '.join(['%s'] * len(columns))})",
            [[row[column] for column in columns] for row in rows],
        )


def split(caller: Caller, store: UUID, move: Move, back_from: UUID | None, taken: dict) -> list:
    """Share a quantity out over batches. taken holds what earlier lines of the same
    document already used, because their movements are not saved yet."""
    sign = 1 if move.qty > 0 else -1
    if back_from:
        # What left with the original, less what has come back since.
        with every_store(caller):
            have = caller.db.execute(
                "SELECT batch_id, (-%s * sum(qty))::bigint AS qty FROM stock_moves "
                "WHERE item_id = %s AND (document_id = %s OR transfer_id = %s OR document_id IN "
                "  (SELECT id FROM documents WHERE original_id = %s)) "
                "GROUP BY batch_id ORDER BY batch_id",
                (sign, move.item_id, back_from, back_from, back_from),
            ).fetchall()
    elif sign > 0:
        return [(None, move.qty)]
    else:
        have = caller.db.execute(
            "SELECT m.batch_id, sum(m.qty)::bigint AS qty FROM stock_moves m "
            "LEFT JOIN batches b ON b.id = m.batch_id WHERE m.item_id = %s AND m.store_id = %s "
            "GROUP BY m.batch_id, b.expires "
            "ORDER BY b.expires < %s, b.expires IS NULL, b.expires, m.batch_id",
            (move.item_id, store, today()),
        ).fetchall()
    left, pieces = abs(move.qty), []
    for row in have:
        key = (move.item_id, row["batch_id"])
        some = min(left, max(row["qty"] - taken.get(key, 0), 0))
        if some:
            taken[key] = taken.get(key, 0) + some
            pieces.append((row["batch_id"], sign * some))
            left -= some
    if left:
        pieces.append((None, sign * left))
    return pieces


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
        "FROM batches b JOIN stock_moves m ON m.batch_id = b.id JOIN items i ON i.id = b.item_id "
        "WHERE i.active AND i.tracks_batches GROUP BY b.id HAVING sum(m.qty) > 0 "
        "ORDER BY b.item_id, b.expires NULLS LAST, b.created_at"
    ).fetchall()


@router.get("/api/batches")
def batches(caller: Annotated[Caller, needs("stock.batches.view")]):
    """Batches in stock, or below zero, with what they are worth."""
    rows = caller.db.execute(
        "SELECT b.id, b.item_id, i.name AS item, i.unit, i.barcode, b.number, b.expires, b.price, "
        "       b.mrp, i.cost, coalesce(sum(m.qty), 0)::bigint AS qty "
        "FROM batches b JOIN items i ON i.id = b.item_id LEFT JOIN stock_moves m ON m.batch_id = b.id "
        "GROUP BY b.id, i.id HAVING coalesce(sum(m.qty), 0) <> 0 "
        "ORDER BY b.expires NULLS LAST, i.name"
    ).fetchall()
    for row in rows:
        cost = row.pop("cost")
        if caller.can("items.cost.view"):
            row["value"] = None if cost is None else round(max(row["qty"], 0) * cost / 1000)
    return rows


class BatchEdit(BaseModel):
    number: BatchNumber = None
    expires: date | None = None
    price: Paise | None = None
    mrp: Paise | None = None


@router.patch("/api/batches/{batch_id}", status_code=204)
def edit_batch(
    batch_id: UUID, body: BatchEdit, caller: Annotated[Caller, needs("stock.batches.edit")]
):
    try:
        update(caller, "batches", batch_id, body)
    except UniqueViolation:
        raise HTTPException(409, "This item already has a batch with this number") from None


