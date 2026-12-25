"""Quotations, and customer orders with an advance.

Neither moves stock nor counts as a sale. The bill made from it does. An advance is a
payment on the customer's account, so the bill that follows uses it up through the dues.
No GST is due on an advance for goods.
"""

from datetime import UTC, date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core import Caller, between, every_store, fingerprint, lock, needs, one_store
from app.documents import next_number
from app.dues import LIMIT
from app.fields import MAX_AMOUNT, Address, Free, Note, Paise, Phone, Qty
from app.money import Payment, record
from app.parties import add_entry, find_party, reverse_payment
from app.taxes import round_off, times

router = APIRouter()

See = Annotated[Caller, needs("billing.orders.view")]
Edit = Annotated[Caller, needs("billing.orders.edit")]


class SaleOrderLine(BaseModel):
    item_id: UUID
    qty: Qty
    free: Free = 0
    price: Paise
    discount: Annotated[int, Field(ge=0, le=MAX_AMOUNT)] = 0


class SaleOrder(BaseModel):
    id: UUID
    kind: Literal["quote", "order"]
    party_id: UUID | None = None
    party_name: Annotated[str, Field(max_length=120)] = ""
    phone: Phone = ""
    due: date | None = None
    address: Address = ""
    note: Note = ""
    lines: Annotated[list[SaleOrderLine], Field(min_length=1, max_length=500)]
    advance: Annotated[list[Payment], Field(max_length=6)] = []
    salesperson_id: UUID | None = None
    party_ref: Annotated[str, Field(max_length=60)] = ""  # the customer's own order number
    hold: bool = False  # keep the goods for this customer


LINES = (
    # An item can be on several lines, such as one for each batch. The first ones are billed first.
    # Goods that come back do not open the order again.
    "SELECT l.*, greatest(least(l.qty, coalesce((SELECT sum(x.qty) FROM documents d JOIN document_lines x ON x.document_id = d.id "
    "  WHERE x.item_id = l.item_id AND d.sale_order_id = l.order_id AND d.kind = 'sale'), 0) "
    "  - coalesce(sum(l.qty) OVER (PARTITION BY l.order_id, l.item_id ORDER BY l.line "
    "      ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING), 0)), 0)::bigint AS billed "
    "FROM sale_order_lines l"
)
LISTING = (
    "SELECT o.id, o.kind, o.number, o.at, o.party_id, o.party_name, o.phone, o.due, o.address, "
    "  o.note, o.total, o.advance, o.salesperson_id, o.hold, o.party_ref, s.name AS store, u.name AS made_by, "
    "  coalesce(a.name, '') AS beat, "
    "  CASE WHEN e.order_id IS NOT NULL THEN 'closed' WHEN b.left_over = 0 THEN 'billed' "
    "       WHEN b.billed > 0 THEN 'partly' ELSE 'open' END AS state, "
    "  o.kind = 'quote' AND e.order_id IS NULL AND coalesce(o.due < (now() AT TIME ZONE 'Asia/Kolkata')::date, false) AS expired "
    "FROM sale_orders o JOIN stores s ON s.id = o.store_id JOIN users u ON u.id = o.user_id "
    "LEFT JOIN parties p ON p.id = o.party_id LEFT JOIN beats a ON a.id = p.beat_id "
    "LEFT JOIN sale_order_ends e ON e.order_id = o.id "
    "CROSS JOIN LATERAL (SELECT count(*) FILTER (WHERE billed < qty) AS left_over, "
    f"  sum(billed) AS billed FROM ({LINES} WHERE l.order_id = o.id) x) b "
)


@router.get("/api/sale-orders")
def sale_orders(start: date, end: date, caller: See):
    """Orders still to be handed over, and everything made in this period."""
    return caller.db.execute(
        f"SELECT * FROM ({LISTING}) o WHERE (kind = 'order' AND state IN ('open', 'partly')) "
        "OR (at >= %s AND at < %s) "
        "ORDER BY (kind = 'order' AND state IN ('open', 'partly')) DESC, at DESC",
        between(start, end),
    ).fetchall()


@router.get("/api/sale-orders/{order_id}")
def sale_order(order_id: UUID, caller: See):
    found = caller.db.execute(
        f"SELECT o.*, w.address AS store_address FROM ({LISTING}) o "
        "JOIN sale_orders r ON r.id = o.id JOIN stores w ON w.id = r.store_id WHERE o.id = %s",
        (order_id,),
    ).fetchone()
    if not found:
        raise HTTPException(404, "Not found")
    found["lines"] = caller.db.execute(
        f"SELECT line, item_id, name, hsn, unit, gst_bp, qty, price, discount, free, billed FROM ({LINES} "
        "WHERE l.order_id = %s) x ORDER BY line", (order_id,),
    ).fetchall()
    found["bills"] = caller.db.execute(
        "SELECT id, number, at, total, advance FROM documents WHERE sale_order_id = %s ORDER BY at",
        (order_id,),
    ).fetchall()
    found["refunded"] = bool(caller.db.execute(
        "SELECT 1 FROM party_entries WHERE reverses = %s", (order_id,)
    ).fetchone())
    return found


@router.post("/api/sale-orders", status_code=201)
def add_sale_order(body: SaleOrder, caller: Edit):
    return save_order(caller, body)


def save_order(caller: Caller, body: SaleOrder) -> dict:
    request_hash = fingerprint(body)
    lock(caller, body.id)
    with every_store(caller):
        old = caller.db.execute(
            "SELECT id, number, request_hash FROM sale_orders WHERE id = %s", (body.id,)
        ).fetchone()
    if old:
        if old.pop("request_hash") != request_hash:
            raise HTTPException(409, "Something different was already saved with this ID")
        return old
    if body.party_id:
        party = find_party(caller, body.party_id, "customer")
        body.party_name, body.phone = party["name"], body.phone or party["phone"]
    elif body.kind == "order" or body.advance or body.hold:
        raise HTTPException(422, "Choose the customer first")
    body.hold = body.hold and body.kind == "order"
    items = {
        row["id"]: row for row in caller.db.execute(
            "SELECT id, name, hsn, unit, gst_bp FROM items WHERE id = ANY(%s)",
            ([line.item_id for line in body.lines],),
        )
    }
    net = 0
    for line in body.lines:
        gross = times(line.price, line.qty)
        if line.item_id not in items:
            raise HTTPException(422, "An item is unknown")
        if line.discount > gross:
            raise HTTPException(422, "A discount is more than the price")
        net += gross - line.discount
    total = net + round_off(net)
    advance = sum(one.amount for one in body.advance)
    if advance > total or (body.kind == "quote" and advance):
        raise HTTPException(422, "The advance is more than the order")
    store = one_store(caller)
    number = next_number(caller, "SO" if body.kind == "order" else "QT", datetime.now(UTC))
    values = body.model_dump(exclude={"lines", "advance"}) | {
        "business_id": caller.business_id, "store_id": store, "number": number, "total": total,
        "advance": advance, "user_id": caller.user_id, "request_hash": request_hash,
    }
    caller.db.execute(
        f"INSERT INTO sale_orders ({', '.join(values)}) "
        f"VALUES ({', '.join(['%s'] * len(values))})", list(values.values()),
    )
    with caller.db.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO sale_order_lines VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            [
                (caller.business_id, body.id, place, line.item_id, item["name"], item["hsn"],
                 item["unit"], item["gst_bp"], line.qty, line.price, line.discount, line.free)
                for place, line in enumerate(body.lines, start=1)
                for item in [items[line.item_id]]
            ],
        )
    if advance:
        note = f"Advance for {number}"
        add_entry(caller, body.party_id, -advance, "payment", id=body.id, note=note)
        for one in body.advance:
            record(caller, store, one.method, one.amount, "customer_payment", note=note,
                   party_entry_id=body.id)
    return {"id": body.id, "number": number} | over_credit(caller, body)


def over_credit(caller: Caller, body: SaleOrder) -> dict:
    """A warning when all open orders of this customer, once billed, pass the credit limit. It stops nothing."""
    if body.kind != "order":
        return {}
    with every_store(caller):
        found = caller.db.execute(
            f"SELECT {LIMIT} AS most, coalesce((SELECT sum(amount) FROM party_entries e WHERE e.party_id = p.id), 0)::bigint AS balance, "
            "  coalesce((SELECT sum((x.price * x.qty / 1000.0 - x.discount) * (x.qty - x.billed) / x.qty) FROM ("
            f"    {LINES} JOIN sale_orders o ON o.id = l.order_id WHERE o.party_id = p.id AND o.kind = 'order' "
            "      AND NOT EXISTS (SELECT FROM sale_order_ends e WHERE e.order_id = o.id)) x), 0)::bigint AS ordered "
            "FROM parties p WHERE p.id = %s", (body.party_id,)).fetchone()
    more = found["balance"] + found["ordered"] - found["most"] if found["most"] is not None else 0
    return {"over_credit": more} if more > 0 else {}


class Close(BaseModel):
    refund: bool = False  # give the advance back, the same way it came


@router.post("/api/sale-orders/{order_id}/close", status_code=204)
def close_sale_order(order_id: UUID, body: Close, caller: Edit):
    lock(caller, order_id)
    found = sale_order(order_id, caller)
    if body.refund:
        if found["bills"]:
            raise HTTPException(409, "Part of this order is billed. Settle the rest from the "
                                "customer's account.")
        if found["advance"]:
            reverse_payment(caller, found["party_id"], order_id)
    caller.db.execute(
        "INSERT INTO sale_order_ends (order_id, business_id, user_id) VALUES (%s, %s, %s) "
        "ON CONFLICT DO NOTHING", (order_id, caller.business_id, caller.user_id),
    )
