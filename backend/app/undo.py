"""Undoing something that was made or repacked by mistake: its stock movements the other way round."""

from uuid import UUID

from fastapi import HTTPException

from app.core import Caller, every_store, lock
from app.stock import Move, enter

NOT_UNDONE = "NOT EXISTS (SELECT FROM work_undone w WHERE w.work_id = {}.id)"


def undo(caller: Caller, work_id: UUID, made: UUID, kind: str, costs: dict[UUID, int] | None = None) -> None:
    """costs is what other things that came out of it were worth, for one unit."""
    lock(caller, work_id)
    with every_store(caller):
        if caller.db.execute("SELECT 1 FROM work_undone WHERE work_id = %s", (work_id,)).fetchone():
            return
        moves = caller.db.execute(
            "SELECT m.store_id, m.item_id, m.batch_id, m.qty, round(m.avg_cost)::bigint AS cost, i.name FROM stock_moves m "
            "JOIN items i ON i.id = m.item_id WHERE m.work_id = %s ORDER BY m.qty DESC", (work_id,)).fetchall()
        if not moves:
            raise HTTPException(409, "This is from before it could be undone. Correct the stock instead.")
        new_cost = caller.db.execute(
            "SELECT cost FROM stock_moves WHERE work_id = %s AND item_id = %s", (work_id, made)).fetchone()["cost"]
    known = {made: new_cost, **(costs or {})}
    store = moves[0]["store_id"]
    if caller.store and caller.store != store:
        raise HTTPException(403, "This was made in another store")
    for one in moves:
        if one["qty"] <= 0:
            continue
        have = caller.db.execute(
            "SELECT coalesce(sum(qty), 0)::bigint AS n FROM stock_totals WHERE item_id = %s AND store_id = %s "
            "AND batch_id IS NOT DISTINCT FROM %s", (one["item_id"], store, one["batch_id"])).fetchone()["n"]
        if have < one["qty"]:
            raise HTTPException(409, f"Only {have / 1000:g} of {one['name']} is left, so this cannot be undone")
    caller.db.execute("INSERT INTO work_undone (work_id, business_id, user_id) VALUES (%s, %s, %s)",
                      (work_id, caller.business_id, caller.user_id))
    # Each goes back at the cost it moved at.
    enter(caller, store, kind, [
        Move(one["item_id"], -one["qty"], one["batch_id"], cost=known.get(one["item_id"], one["cost"]))
        for one in moves], note="Undone")
