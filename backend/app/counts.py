"""Counting the stock of a store by scanning.

Several people can count at once, and the shop can stay open. Each item is compared
with what the stock was when it was last scanned, so sales made after that do not
matter.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app import approvals
from app.core import Caller, every_store, lock, needs, one_store
from app.fields import Name
from app.stock import AVERAGE, Move, approve_loss, enter
from app.taxes import times

router = APIRouter()

See = Annotated[Caller, needs("stock.counts.view")]
Edit = Annotated[Caller, needs("stock.counts.edit")]

LISTING = (
    "SELECT c.id, c.name, c.at, c.store_id, s.name AS store, u.name AS by, e.at AS ended_at, "
    "       CASE WHEN e.count_id IS NULL THEN 'open' WHEN e.cancelled THEN 'cancelled' "
    "            ELSE 'finished' END AS state, "
    "       (SELECT count(DISTINCT item_id) FROM stock_count_entries n WHERE n.count_id = c.id) "
    "         AS items "
    "FROM stock_counts c JOIN stores s ON s.id = c.store_id JOIN users u ON u.id = c.user_id "
    "LEFT JOIN stock_count_ends e ON e.count_id = c.id "
)


@router.get("/api/counts")
def counts(caller: See):
    return caller.db.execute(LISTING + "ORDER BY c.at DESC LIMIT 200").fetchall()


# Movements m of the batch that was counted in row n. Without a batch these are all others: a batch
# that somebody counted by its number is not a part of the rest.
SAME_GOODS = (
    "m.item_id = n.item_id AND CASE WHEN n.batch_id IS NOT NULL THEN m.batch_id = n.batch_id ELSE NOT EXISTS ("
    "  SELECT FROM stock_count_entries o WHERE o.count_id = %(count)s AND o.item_id = n.item_id AND o.batch_id = m.batch_id "
    "  GROUP BY o.batch_id HAVING sum(o.qty) <> 0 OR NOT bool_or(o.moved)) END"
)


# What was counted. Where every scan was moved to another batch, nobody has counted anything.
COUNTED = (
    "SELECT item_id, batch_id, sum(qty)::bigint AS counted, max(at) AS last FROM stock_count_entries "
    "WHERE count_id = %(count)s GROUP BY item_id, batch_id HAVING sum(qty) <> 0 OR NOT bool_or(moved)"
)


def compare(caller: Caller, count: dict) -> list[dict]:
    """Each counted item, or batch of it, with what the system expected. After the count was
    finished, the difference is the correction that was made."""
    if count["state"] == "finished":
        expected = (
            "(n.counted - coalesce((SELECT sum(m.qty) FROM stock_moves m "
            f" WHERE {SAME_GOODS} AND m.count_id = %(count)s), 0))::bigint"
        )
    else:
        expected = (
            f"coalesce((SELECT sum(m.qty) FROM stock_moves m WHERE {SAME_GOODS} "
            " AND m.store_id = %(store)s AND m.at <= n.last), 0)::bigint"
        )
    rows = caller.db.execute(
        f"SELECT n.item_id, n.batch_id, b.number AS batch, b.expires, i.name, i.unit, i.pack, i.barcode, {AVERAGE} AS cost, n.counted, n.last, "
        f"       {expected} AS expected FROM ({COUNTED}) n JOIN items i ON i.id = n.item_id "
        "LEFT JOIN batches b ON b.id = n.batch_id "
        "ORDER BY n.last DESC", {"count": count["id"], "store": count["store_id"]},
    ).fetchall()
    for row in rows:
        cost = row.pop("cost")
        if caller.can("items.cost.view"):
            row["value"] = (
                None if cost is None else round((row["counted"] - row["expected"]) * cost / 1000)
            )
    return rows


def missed(caller: Caller, count: dict) -> list[dict]:
    """In stock by the system, but not counted by anyone. An item without any count is one row, and
    of the others each batch that nobody saw."""
    return caller.db.execute(
        f"WITH n AS ({COUNTED}) SELECT i.id AS item_id, x.batch_id, b.number AS batch, i.name, i.unit, i.pack, sum(x.qty)::bigint AS expected FROM ("
        "  SELECT m.item_id, m.qty, CASE WHEN EXISTS (SELECT FROM n WHERE n.item_id = m.item_id) THEN m.batch_id END AS batch_id FROM stock_totals m WHERE m.store_id = %(store)s "
        "    AND NOT EXISTS (SELECT FROM n WHERE n.item_id = m.item_id "
        "      AND (n.batch_id IS NULL OR n.batch_id = m.batch_id))) x "
        "JOIN items i ON i.id = x.item_id LEFT JOIN batches b ON b.id = x.batch_id "
        "GROUP BY i.id, x.batch_id, b.number HAVING sum(x.qty) <> 0 ORDER BY i.name, b.number",
        {"count": count["id"], "store": count["store_id"]}).fetchall()


def find(caller: Caller, count_id: UUID) -> dict:
    found = caller.db.execute(LISTING + "WHERE c.id = %s", (count_id,)).fetchone()
    if not found:
        raise HTTPException(404, "No such stock count")
    return found


def still_open(caller: Caller, count_id: UUID, shared: bool = False) -> dict:
    lock(caller, count_id, shared)
    found = find(caller, count_id)
    if found["state"] != "open":
        raise HTTPException(409, f"This count is already {found['state']}")
    return found


@router.get("/api/counts/{count_id}")
def count(count_id: UUID, caller: See):
    found = find(caller, count_id)
    found["lines"] = compare(caller, found)
    if caller.can("stock.levels.view"):
        found["missed"] = missed(caller, found) if found["state"] == "open" else []
    # To choose from, for whoever looks at the batch on the pack.
    found["batches"] = caller.db.execute(
        "SELECT b.id, b.item_id, b.number, b.expires FROM batches b JOIN items i ON i.id = b.item_id AND i.tracks_batches "
        "WHERE EXISTS (SELECT FROM stock_totals t WHERE t.batch_id = b.id AND t.store_id = %(store)s AND t.qty <> 0) "
        "  OR b.created_at > now() - interval '1 year' ORDER BY b.expires NULLS LAST, b.number",
        {"store": found["store_id"]}).fetchall() if found["state"] == "open" else []
    return found


class NewCount(BaseModel):
    id: UUID
    name: Name


@router.post("/api/counts", status_code=204)
def start_count(body: NewCount, caller: Edit):
    lock(caller, body.id)
    with every_store(caller):
        if caller.db.execute("SELECT 1 FROM stock_counts WHERE id = %s", (body.id,)).fetchone():
            return
    caller.db.execute(
        "INSERT INTO stock_counts (id, business_id, store_id, name, user_id) "
        "VALUES (%s, %s, %s, %s, %s)",
        (body.id, caller.business_id, one_store(caller), body.name, caller.user_id),
    )


class Entry(BaseModel):
    id: UUID
    item_id: UUID
    batch_id: UUID | None = None
    moved: bool = False  # this scan goes to another batch
    qty: Annotated[int, Field(ge=-1_000_000_000, le=1_000_000_000)]  # below zero takes back


@router.post("/api/counts/{count_id}/entries", status_code=204)
def add_entries(
    count_id: UUID, entries: Annotated[list[Entry], Field(max_length=500)], caller: Edit
):
    still_open(caller, count_id, shared=True)
    named = {one.batch_id: one.item_id for one in entries if one.batch_id}
    known = {row["id"]: row["item_id"] for row in caller.db.execute(
        "SELECT id, item_id FROM batches WHERE id = ANY(%s)", (list(named),))}
    if named != known:
        raise HTTPException(422, "This batch does not belong to the item")
    with caller.db.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO stock_count_entries (id, business_id, count_id, item_id, batch_id, moved, qty, user_id) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
            [(one.id, caller.business_id, count_id, one.item_id, one.batch_id, one.moved, one.qty, caller.user_id)
             for one in entries],
        )


class Finish(BaseModel):
    missed_are_gone: bool = False  # Items in stock that nobody counted become zero.


def end(caller: Caller, count_id: UUID, cancelled: bool) -> None:
    caller.db.execute(
        "INSERT INTO stock_count_ends (count_id, business_id, cancelled, user_id) "
        "VALUES (%s, %s, %s, %s)", (count_id, caller.business_id, cancelled, caller.user_id),
    )


def taken_from(caller: Caller, count: dict, item: UUID, batch: UUID | None, change: int, named: set[UUID]) -> list[Move]:
    """Where a correction belongs. What is missing from the rest cannot come out of the batches that
    were counted by themselves."""
    if batch or change > 0 or not named:
        return [Move(item, change, batch)]
    moves = []
    for row in caller.db.execute(
        "SELECT t.batch_id, sum(t.qty)::bigint AS qty FROM stock_totals t JOIN batches b ON b.id = t.batch_id "
        "WHERE t.item_id = %s AND t.store_id = %s AND NOT t.batch_id = ANY(%s) GROUP BY t.batch_id, b.expires, b.number "
        "HAVING sum(t.qty) > 0 ORDER BY b.expires NULLS LAST, b.number", (item, count["store_id"], list(named))):
        less = min(row["qty"], -change)
        if less:
            moves.append(Move(item, -less, row["batch_id"]))
            change += less
    if change:
        raise HTTPException(409, "Sales went on after this item was counted by batch. Count its other batches again.")
    return moves


@router.post("/api/counts/{count_id}/finish", status_code=204)
@approvals.guarded("count", "stock.counts.edit", "count_id")
def finish_count(count_id: UUID, body: Finish, caller: Edit):
    """Correct the stock of every counted item."""
    found = still_open(caller, count_id)
    rows = compare(caller, found)
    changes = {(row["item_id"], row["batch_id"]): row["counted"] - row["expected"] for row in rows}
    if any(row["counted"] < 0 for row in rows):
        raise HTTPException(422, "A counted quantity is below zero. Correct it first.")
    if body.missed_are_gone:
        for row in missed(caller, found):
            changes[row["item_id"], row["batch_id"]] = -row["expected"]
    # Goods that were only counted in another batch are not missing.
    items = {item: sum(change for (one, _), change in changes.items() if one == item) for item, _ in changes}
    prices = caller.db.execute(
        "SELECT id, price FROM items WHERE NOT is_service AND id = ANY(%s)", (list(items),)).fetchall()
    missing = sum(times(row["price"], max(-items[row["id"]], 0)) for row in prices)
    approve_loss(caller, "count", body, missing, f"Finish the stock count “{found['name']}”, with goods missing",
                 found["store_id"], target=count_id)
    end(caller, count_id, False)
    enter(caller, found["store_id"], "adjustment",
          [move for (item, batch), change in changes.items() if change
           for move in taken_from(caller, found, item, batch, change, {b for i, b in changes if i == item and b})],
          note=f"Stock count: {found['name']}"[:300], count_id=count_id)


@router.post("/api/counts/{count_id}/cancel", status_code=204)
def cancel_count(count_id: UUID, caller: Edit):
    still_open(caller, count_id)
    end(caller, count_id, True)
