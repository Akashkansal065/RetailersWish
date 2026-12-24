"""Counting the stock of a store by scanning.

Several people can count at once, and the shop can stay open. Each item is compared
with what the stock was when it was last scanned, so sales made after that do not
matter.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core import Caller, every_store, lock, needs, one_store
from app.fields import Name
from app.stock import AVERAGE, Move, enter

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


def compare(caller: Caller, count: dict) -> list[dict]:
    """Each counted item with what the system expected. After the count was finished,
    the difference is the correction that was made."""
    if count["state"] == "finished":
        expected = (
            "(n.counted - coalesce((SELECT sum(m.qty) FROM stock_moves m "
            " WHERE m.item_id = n.item_id AND m.count_id = %(count)s), 0))::bigint"
        )
    else:
        expected = (
            "coalesce((SELECT sum(m.qty) FROM stock_moves m WHERE m.item_id = n.item_id "
            " AND m.store_id = %(store)s AND m.at <= n.last), 0)::bigint"
        )
    rows = caller.db.execute(
        f"SELECT n.item_id, i.name, i.unit, i.pack, i.barcode, {AVERAGE} AS cost, n.counted, n.last, "
        f"       {expected} AS expected FROM ("
        "  SELECT item_id, sum(qty)::bigint AS counted, max(at) AS last FROM stock_count_entries "
        "  WHERE count_id = %(count)s GROUP BY item_id) n JOIN items i ON i.id = n.item_id "
        "ORDER BY n.last DESC", {"count": count["id"], "store": count["store_id"]},
    ).fetchall()
    for row in rows:
        cost = row.pop("cost")
        if caller.can("items.cost.view"):
            row["value"] = (
                None if cost is None else round((row["counted"] - row["expected"]) * cost / 1000)
            )
    return rows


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
        # In stock by the system, but not counted by anyone.
        found["missed"] = caller.db.execute(
            "SELECT i.id AS item_id, i.name, i.unit, i.pack, sum(m.qty)::bigint AS expected "
            "FROM stock_totals m JOIN items i ON i.id = m.item_id WHERE m.store_id = %(store)s "
            "AND NOT EXISTS (SELECT FROM stock_count_entries n "
            "  WHERE n.count_id = %(count)s AND n.item_id = i.id) "
            "GROUP BY i.id HAVING sum(m.qty) <> 0 ORDER BY i.name",
            {"store": found["store_id"], "count": count_id},
        ).fetchall() if found["state"] == "open" else []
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
    qty: Annotated[int, Field(ge=-1_000_000_000, le=1_000_000_000)]  # below zero takes back


@router.post("/api/counts/{count_id}/entries", status_code=204)
def add_entries(
    count_id: UUID, entries: Annotated[list[Entry], Field(max_length=500)], caller: Edit
):
    still_open(caller, count_id, shared=True)
    with caller.db.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO stock_count_entries (id, business_id, count_id, item_id, qty, user_id) "
            "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
            [(one.id, caller.business_id, count_id, one.item_id, one.qty, caller.user_id)
             for one in entries],
        )


class Finish(BaseModel):
    missed_are_gone: bool = False  # Items in stock that nobody counted become zero.


def end(caller: Caller, count_id: UUID, cancelled: bool) -> None:
    caller.db.execute(
        "INSERT INTO stock_count_ends (count_id, business_id, cancelled, user_id) "
        "VALUES (%s, %s, %s, %s)", (count_id, caller.business_id, cancelled, caller.user_id),
    )


@router.post("/api/counts/{count_id}/finish", status_code=204)
def finish_count(count_id: UUID, body: Finish, caller: Edit):
    """Correct the stock of every counted item."""
    found = still_open(caller, count_id)
    rows = compare(caller, found)
    changes = {row["item_id"]: row["counted"] - row["expected"] for row in rows}
    if any(row["counted"] < 0 for row in rows):
        raise HTTPException(422, "A counted quantity is below zero. Correct it first.")
    if body.missed_are_gone:
        for row in caller.db.execute(
            "SELECT item_id, sum(qty)::bigint AS qty FROM stock_totals WHERE store_id = %s "
            "GROUP BY item_id", (found["store_id"],),
        ).fetchall():
            changes.setdefault(row["item_id"], -row["qty"])
    end(caller, count_id, False)
    enter(caller, found["store_id"], "adjustment",
          [Move(item, change) for item, change in changes.items() if change],
          note=f"Stock count: {found['name']}"[:300], count_id=count_id)


@router.post("/api/counts/{count_id}/cancel", status_code=204)
def cancel_count(count_id: UUID, caller: Edit):
    still_open(caller, count_id)
    end(caller, count_id, True)
