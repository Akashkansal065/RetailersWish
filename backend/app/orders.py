"""Purchase orders, and suggestions for what to order."""

from datetime import UTC, date, datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.core import Caller, between, every_store, fingerprint, lock, needs, one_store
from app.documents import next_number
from app.fields import Note, Paise, Qty
from app.parties import find_party
from app.stock import HELD
from app.stock_requests import ASKED

router = APIRouter()

See = Annotated[Caller, needs("purchases.orders.view")]
Edit = Annotated[Caller, needs("purchases.orders.edit")]


class OrderLine(BaseModel):
    item_id: UUID
    qty: Qty
    price: Paise | None = None


class Order(BaseModel):
    id: UUID
    supplier_id: UUID
    expected: date | None = None
    lines: Annotated[list[OrderLine], Field(min_length=1, max_length=1000)]
    note: Note = ""


# What has come in on each line of an order, counting goods sent back as not received.
LINES = (
    "SELECT l.*, coalesce((SELECT sum(CASE WHEN d.kind = 'purchase' THEN x.qty ELSE -x.qty END) "
    "  FROM documents d JOIN document_lines x ON x.document_id = d.id "
    "  WHERE x.item_id = l.item_id AND (d.order_id = l.order_id OR d.original_id IN "
    "    (SELECT id FROM documents WHERE order_id = l.order_id))), 0)::bigint "
    # Goods that came before their bill are here as well.
    "  + coalesce((SELECT sum(g.qty) FROM receipts r JOIN receipt_lines g ON g.receipt_id = r.id "
    "    WHERE r.order_id = l.order_id AND g.item_id = l.item_id "
    # Also when their bill covers several orders, and so belongs to none of them.
    "    AND NOT EXISTS (SELECT FROM receipt_ends e LEFT JOIN documents b ON b.id = e.document_id "
    "      WHERE e.receipt_id = r.id AND (b.id IS NULL OR b.order_id = r.order_id))), 0)::bigint AS received "
    "FROM purchase_order_lines l"
)
STATE = (
    "CASE WHEN e.order_id IS NOT NULL THEN 'closed' WHEN left_over.lines = 0 THEN 'received' "
    "     WHEN left_over.received > 0 THEN 'partly' ELSE 'open' END"
)
LISTING = (
    f"SELECT o.id, o.number, o.at, o.expected, o.note, o.supplier_id, p.name AS supplier, "
    f"  s.name AS store, u.name AS made_by, left_over.total, {STATE} AS state "
    "FROM purchase_orders o JOIN parties p ON p.id = o.supplier_id "
    "JOIN stores s ON s.id = o.store_id JOIN users u ON u.id = o.user_id "
    "LEFT JOIN purchase_order_ends e ON e.order_id = o.id "
    "CROSS JOIN LATERAL (SELECT count(*) FILTER (WHERE received < qty) AS lines, "
    "  sum(received) AS received, round(sum(price * qty / 1000.0))::bigint AS total "
    f"  FROM ({LINES} WHERE l.order_id = o.id) x) left_over "
)


@router.get("/api/orders")
def orders(start: date, end: date, caller: See):
    """Orders still waiting for goods, and those made in this period."""
    return caller.db.execute(
        f"SELECT * FROM ({LISTING}) o WHERE state IN ('open', 'partly') OR (at >= %s AND at < %s) "
        "ORDER BY state IN ('open', 'partly') DESC, at DESC", between(start, end),
    ).fetchall()


def runs_low(row: dict, have: int) -> bool:
    """At the warning level, or gone before a new delivery comes, at the speed of the last 30 days."""
    wait = 7 if row["lead_days"] is None else row["lead_days"]
    return 0 < row["low_stock"] >= have or have < 0 or have * 30 < row["sold"] * wait


def target(row: dict, days: int) -> int:
    """What a store should hold to sell for this many days."""
    return max(2 * row["low_stock"], row["sold"] * (days + (row["lead_days"] or 0)) // 30, row["low_stock"])


def to_reach(goal: int, have: int) -> int:
    """Whole units, so 2.3 kg becomes 3 kg."""
    return max(-(-(goal - have) // 1000), 1) * 1000


def to_order(row: dict, qty: int) -> int:
    """At least what the supplier sends at once, in whole cases."""
    case = max(row["case_size"], 1) * 1000
    qty = max(qty, row["order_min"])
    return -(-qty // case) * case if row["case_size"] > 1 else qty


def last_suppliers(caller: Caller, items: list[UUID]) -> dict[UUID, dict]:
    with every_store(caller):  # A supplier used by one store is good for the others.
        rows = caller.db.execute(
            "SELECT DISTINCT ON (l.item_id) l.item_id, d.party_id, p.name "
            "FROM document_lines l JOIN documents d ON d.id = l.document_id "
            "JOIN parties p ON p.id = d.party_id WHERE d.kind = 'purchase' AND p.active "
            "AND l.item_id = ANY(%s) ORDER BY l.item_id, d.at DESC", (items,),
        ).fetchall()
    return {row["item_id"]: row for row in rows}


@router.get("/api/orders/suggestions")
def suggestions(caller: Edit, days: Annotated[int, Query(ge=1, le=365)] = 30):
    """Items to order now, with enough to sell for this many days.

    An item is listed when what is in stock or already coming is at its warning level
    or would run out before a new delivery comes, at the speed of the last 30 days. That
    takes the days set for the item, or a week. Goods held for customers count as gone, and
    goods that another store was asked to send count as coming.
    """
    store = one_store(caller)
    rows = caller.db.execute(
        "WITH stock AS (SELECT item_id, sum(qty) AS qty FROM stock_totals "
        "  WHERE store_id = %(store)s GROUP BY item_id), "
        "sales AS (SELECT item_id, -sum(qty) AS sold FROM stock_moves WHERE store_id = %(store)s "
        "  AND (kind IN ('sale', 'sale_return') OR (kind IN ('made', 'repack') AND qty < 0)) "  # Used up counts as sold.
        "  AND at >= %(since)s GROUP BY item_id), "
        f"ordered AS (SELECT item_id, sum(greatest(x.qty - x.received, 0)) AS qty FROM ({LINES}) x "
        "  JOIN purchase_orders o ON o.id = x.order_id WHERE o.store_id = %(store)s "
        "  AND NOT EXISTS (SELECT FROM purchase_order_ends e WHERE e.order_id = o.id) "
        "  GROUP BY item_id), "
        "sent AS (SELECT l.item_id, sum(l.qty) AS qty FROM transfer_lines l "
        "  JOIN transfers t ON t.id = l.transfer_id WHERE t.to_store = %(store)s AND NOT EXISTS "
        "    (SELECT FROM transfer_receipts r WHERE r.transfer_id = t.id) GROUP BY l.item_id), "
        f"asked AS (SELECT item_id, sum(qty) AS qty FROM ({ASKED}) x WHERE to_store = %(store)s GROUP BY item_id), "
        f"held AS (SELECT item_id, sum(qty) AS qty FROM ({HELD}) h WHERE store_id = %(store)s GROUP BY item_id) "
        "SELECT i.id AS item_id, i.name, i.unit, i.barcode, i.gst_bp, i.cost, "
        "  coalesce(v.low_stock, i.low_stock) AS low_stock, "
        "  coalesce(s.qty, 0)::bigint AS stock, greatest(coalesce(b.sold, 0), 0)::bigint AS sold, "
        "  (coalesce(o.qty, 0) + coalesce(t.qty, 0) + coalesce(a.qty, 0))::bigint AS coming, coalesce(h.qty, 0)::bigint AS held, "
        "  i.lead_days, i.order_min, i.case_size "
        "FROM items i LEFT JOIN stock s ON s.item_id = i.id LEFT JOIN sales b ON b.item_id = i.id "
        "LEFT JOIN store_levels v ON v.item_id = i.id AND v.store_id = %(store)s "
        "LEFT JOIN ordered o ON o.item_id = i.id LEFT JOIN sent t ON t.item_id = i.id "
        "LEFT JOIN held h ON h.item_id = i.id LEFT JOIN asked a ON a.item_id = i.id "
        "WHERE i.active AND NOT i.is_service ORDER BY i.name",
        {"store": store, "since": datetime.now(UTC) - timedelta(days=30)},
    ).fetchall()
    found = []
    for row in rows:
        have = row["stock"] + row["coming"] - row["held"]
        if runs_low(row, have):
            row["suggested"] = to_order(row, to_reach(target(row, days), have))
            found.append(row)
    suppliers = last_suppliers(caller, [row["item_id"] for row in found])
    for row in found:
        supplier = suppliers.get(row["item_id"])
        row["supplier_id"] = supplier and supplier["party_id"]
        row["supplier"] = supplier and supplier["name"]
        if not caller.can("items.cost.view"):
            del row["cost"]
    return found


@router.get("/api/orders/{order_id}")
def order(order_id: UUID, caller: See):
    found = caller.db.execute(
        f"SELECT o.*, p.phone, p.gstin, p.address, w.address AS store_address, t.gstin AS own_gstin "
        f"FROM ({LISTING}) o JOIN parties p ON p.id = o.supplier_id "
        "JOIN purchase_orders r ON r.id = o.id JOIN stores w ON w.id = r.store_id JOIN store_tax t ON t.id = w.id WHERE o.id = %s",
        (order_id,),
    ).fetchone()
    if not found:
        raise HTTPException(404, "Not found")
    found["lines"] = caller.db.execute(
        f"SELECT line, item_id, name, unit, gst_bp, qty, price, received FROM ({LINES} "
        "WHERE l.order_id = %s) x ORDER BY line", (order_id,),
    ).fetchall()
    found["purchases"] = caller.db.execute(
        "SELECT id, number, at, total, supplier_ref FROM documents WHERE order_id = %s ORDER BY at",
        (order_id,),
    ).fetchall()
    return found


@router.post("/api/orders", status_code=201)
def add_order(body: Order, caller: Edit):
    request_hash = fingerprint(body)
    lock(caller, body.id)
    with every_store(caller):
        old = caller.db.execute(
            "SELECT id, number, request_hash FROM purchase_orders WHERE id = %s", (body.id,)
        ).fetchone()
    if old:
        if old.pop("request_hash") != request_hash:
            raise HTTPException(409, "Something different was already saved with this ID")
        return old
    find_party(caller, body.supplier_id, "supplier")
    items = {
        row["id"]: row for row in caller.db.execute(
            "SELECT id, name, unit, gst_bp FROM items WHERE id = ANY(%s)",
            ([line.item_id for line in body.lines],),
        )
    }
    if len(items) < len(body.lines):
        raise HTTPException(422, "An item is unknown or listed twice")
    number = next_number(caller, "PO", datetime.now(UTC))
    caller.db.execute(
        "INSERT INTO purchase_orders "
        "(id, business_id, store_id, number, supplier_id, expected, note, user_id, request_hash) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (body.id, caller.business_id, one_store(caller), number, body.supplier_id, body.expected,
         body.note, caller.user_id, request_hash),
    )
    with caller.db.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO purchase_order_lines VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            [
                (caller.business_id, body.id, place, line.item_id, item["name"], item["unit"],
                 item["gst_bp"], line.qty, line.price)
                for place, line in enumerate(body.lines, start=1)
                for item in [items[line.item_id]]
            ],
        )
    return {"id": body.id, "number": number}


@router.post("/api/orders/{order_id}/close", status_code=204)
def close_order(order_id: UUID, caller: Edit):
    """Nothing more is expected on this order."""
    lock(caller, order_id)
    if not caller.db.execute("SELECT 1 FROM purchase_orders WHERE id = %s", (order_id,)).fetchone():
        raise HTTPException(404, "Not found")
    caller.db.execute(
        "INSERT INTO purchase_order_ends (order_id, business_id, user_id) VALUES (%s, %s, %s) "
        "ON CONFLICT DO NOTHING", (order_id, caller.business_id, caller.user_id),
    )
