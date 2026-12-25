"""Restocking every store together.

A store that runs low first gets what another store has too much of. Only the rest is
ordered from suppliers. Nothing moves by itself: stores are asked to send, and orders are
made, for the lines that a person chose.
"""

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID, uuid5

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app import orders, stock_requests
from app.core import Caller, every_store, in_store, needs, today
from app.fields import Paise, Qty
from app.stock import HELD
from app.stock_requests import ASKED

router = APIRouter()

LEVELS = (
    "WITH stock AS (SELECT t.store_id, t.item_id, sum(t.qty) AS qty FROM stock_totals t "
    "  LEFT JOIN batches b ON b.id = t.batch_id WHERE b.expires IS NULL OR b.expires >= %(today)s GROUP BY 1, 2), "
    "sales AS (SELECT store_id, item_id, -sum(qty) AS qty FROM stock_moves "
    "  WHERE (kind IN ('sale', 'sale_return') OR (kind IN ('made', 'repack') AND qty < 0)) AND at >= %(since)s GROUP BY 1, 2), "
    f"asked AS ({ASKED}), "
    "coming AS (SELECT store_id, item_id, sum(qty) AS qty FROM ("
    f"  SELECT o.store_id, x.item_id, greatest(x.qty - x.received, 0) AS qty FROM ({orders.LINES}) x "
    "    JOIN purchase_orders o ON o.id = x.order_id "
    "    WHERE NOT EXISTS (SELECT FROM purchase_order_ends e WHERE e.order_id = o.id) "
    "  UNION ALL SELECT t.to_store, l.item_id, l.qty FROM transfer_lines l JOIN transfers t ON t.id = l.transfer_id "
    "    WHERE NOT EXISTS (SELECT FROM transfer_receipts r WHERE r.transfer_id = t.id) "
    "  UNION ALL SELECT to_store, item_id, qty FROM asked) c GROUP BY 1, 2), "
    "promised AS (SELECT from_store AS store_id, item_id, sum(qty) AS qty FROM ("
    "  SELECT from_store, item_id, qty FROM asked "
    f"  UNION ALL SELECT store_id, item_id, qty FROM ({HELD}) h) p GROUP BY 1, 2) "
    "SELECT s.id AS store_id, s.name AS store, i.id AS item_id, i.name, i.unit, i.cost, i.lead_days, i.order_min, i.case_size, "
    "  coalesce(v.low_stock, i.low_stock) AS low_stock, "
    "  (coalesce(k.qty, 0) - coalesce(p.qty, 0))::bigint AS stock, coalesce(c.qty, 0)::bigint AS coming, "
    "  greatest(coalesce(b.qty, 0), 0)::bigint AS sold "
    "FROM items i CROSS JOIN stores s "
    "LEFT JOIN stock k ON (k.store_id, k.item_id) = (s.id, i.id) LEFT JOIN sales b ON (b.store_id, b.item_id) = (s.id, i.id) "
    "LEFT JOIN coming c ON (c.store_id, c.item_id) = (s.id, i.id) "
    "LEFT JOIN promised p ON (p.store_id, p.item_id) = (s.id, i.id) "
    "LEFT JOIN store_levels v ON (v.store_id, v.item_id) = (s.id, i.id) "
    "WHERE i.active AND NOT i.is_service ORDER BY i.name, s.name"
)


def share(rows: list[dict], days: int) -> tuple[list[dict], list[dict]]:
    """For one item in every store: what to move, and what to buy."""
    spare, later, short = {}, 0, []
    for row in rows:
        have, goal = row["stock"] + row["coming"], orders.target(row, days)
        if orders.runs_low(row, have):
            short.append(((have / row["sold"] if row["sold"] else float("inf"), have), orders.to_reach(goal, have), row))
            continue
        spare[row["store_id"]] = max(row["stock"] - goal, 0) // 1000 * 1000
        # Goods on their way to a store that needs less can be shared once they are there.
        later += max(have - goal, 0) // 1000 * 1000 - spare[row["store_id"]]
    moves, buys = [], []
    by_id = {row["store_id"]: row for row in rows}
    for _, need, row in sorted(short, key=lambda one: one[0]):  # The store that runs out first comes first.
        while need and any(spare.values()):
            # One store that can give everything is less work than two.
            enough = [store for store in spare if spare[store] >= need]
            giver = min(enough, key=spare.get) if enough else max(spare, key=spare.get)
            qty = min(spare[giver], need)
            moves.append({
                "item_id": row["item_id"], "name": row["name"], "unit": row["unit"], "qty": qty,
                "from_store": giver, "from_name": by_id[giver]["store"], "from_stock": by_id[giver]["stock"],
                "from_sold": by_id[giver]["sold"], "to_store": row["store_id"], "to_name": row["store"],
                "to_stock": row["stock"], "to_coming": row["coming"], "to_sold": row["sold"],
            })
            spare[giver] -= qty
            need -= qty
        wait = min(need, later)
        later -= wait
        if need:
            buys.append({
                "item_id": row["item_id"], "name": row["name"], "unit": row["unit"], "cost": row["cost"],
                "store_id": row["store_id"], "store": row["store"], "stock": row["stock"], "coming": row["coming"],
                "sold": row["sold"], "qty": orders.to_order(row, need - wait) if need > wait else 0, "wait": wait,
            })
    return moves, buys


@router.get("/api/restock")
def suggest(
    caller: Annotated[Caller, needs("stock.restock.view")], days: Annotated[int, Query(ge=1, le=365)] = 30
):
    with every_store(caller):
        rows = caller.db.execute(
            LEVELS, {"today": today(), "since": datetime.now(UTC) - timedelta(days=30)}).fetchall()
    items = defaultdict(list)
    for row in rows:
        items[row["item_id"]].append(row)
    moves, buys = [], []
    for one in items.values():
        more = share(one, days)
        moves += more[0]
        buys += more[1]
    suppliers = orders.last_suppliers(caller, [row["item_id"] for row in buys])
    for row in buys:
        supplier = suppliers.get(row["item_id"])
        row["supplier_id"], row["supplier"] = (supplier["party_id"], supplier["name"]) if supplier else (None, None)
        if not caller.can("items.cost.view"):
            del row["cost"]
    return {"moves": moves, "buys": buys}


class MoveLine(BaseModel):
    item_id: UUID
    from_store: UUID
    to_store: UUID
    qty: Qty


class BuyLine(BaseModel):
    item_id: UUID
    store_id: UUID
    supplier_id: UUID
    qty: Qty
    price: Paise | None = None


class Restock(BaseModel):
    id: UUID
    moves: Annotated[list[MoveLine], Field(max_length=5000)] = []
    buys: Annotated[list[BuyLine], Field(max_length=5000)] = []


@router.post("/api/restock", status_code=201)
def make(body: Restock, caller: Annotated[Caller, needs("stock.restock.edit")]):
    """One request for each pair of stores, and one order for each store and supplier."""
    if not body.moves and not body.buys:
        raise HTTPException(422, "Choose at least one line")
    if body.moves and not caller.can("stock.transfers.edit"):
        raise HTTPException(403, "Your role cannot ask stores for transfers")
    if body.buys and not caller.can("purchases.orders.edit"):
        raise HTTPException(403, "Your role cannot make purchase orders")
    between, wanted = defaultdict(list), defaultdict(dict)
    for line in body.moves:
        between[line.from_store, line.to_store].append(stock_requests.RequestLine(item_id=line.item_id, qty=line.qty))
    for line in body.buys:  # Two stores' needs come together when one store takes in both.
        lines = wanted[line.store_id, line.supplier_id]
        if line.item_id in lines:
            lines[line.item_id].qty += line.qty
        else:
            lines[line.item_id] = orders.OrderLine(item_id=line.item_id, qty=line.qty, price=line.price)
    stores = {row["id"] for row in caller.db.execute("SELECT id FROM stores")}
    if any(store not in stores for store in [store for store, _ in wanted] + [store for _, store in between]):
        raise HTTPException(404, "No such store")
    for (sender, receiver), lines in sorted(between.items()):
        with in_store(caller, receiver):
            for part in range(0, len(lines), 500):
                stock_requests.ask(stock_requests.StockRequest(
                    id=uuid5(body.id, f"{sender}{receiver}{part}"), from_store=sender,
                    lines=lines[part:part + 500], note="Restocking"), caller)
    made = []
    for (store, supplier), lines in sorted(wanted.items()):
        every = list(lines.values())
        with in_store(caller, store):
            for part in range(0, len(every), 1000):
                made.append(orders.add_order(orders.Order(
                    id=uuid5(body.id, f"{store}{supplier}{part}"), supplier_id=supplier, lines=every[part:part + 1000],
                    note="Restocking"), caller)["number"])
    return {"requests": len(between), "orders": made}
