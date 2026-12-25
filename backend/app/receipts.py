"""Goods that arrive before the supplier's bill. They can be sold at once. Until the bill comes,
the books show a debt for them at the expected cost."""

from datetime import UTC, date, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StringConstraints

from app import stock
from app.core import Caller, between, every_store, fingerprint, lock, needs, one_store
from app.documents import next_number
from app.fields import Note, Paise, Qty
from app.parties import find_party
from app.stock import NewBatch, batch_for

router = APIRouter()

See = Annotated[Caller, needs("purchases.bills.view")]
Edit = Annotated[Caller, needs("purchases.bills.edit")]


class ReceiptLine(BaseModel):
    item_id: UUID
    qty: Qty
    cost: Paise | None = None  # before tax, if it is known. Otherwise what the item cost last.
    batch: NewBatch | None = None


class Receipt(BaseModel):
    id: UUID
    supplier_id: UUID
    challan: Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)] = ""
    order_id: UUID | None = None
    note: Note = ""
    lines: Annotated[list[ReceiptLine], Field(min_length=1, max_length=1000)]


LISTING = (
    "SELECT r.id, r.number, r.at, r.supplier_id, p.name AS supplier, r.challan, r.order_id, o.number AS order_number, "
    "  r.note, r.store_id, s.name AS store, u.name AS made_by, d.number AS bill, "
    "  CASE WHEN e.receipt_id IS NULL THEN 'waiting' WHEN e.document_id IS NULL THEN 'sent_back' ELSE 'billed' END AS state "
    "FROM receipts r JOIN parties p ON p.id = r.supplier_id JOIN stores s ON s.id = r.store_id "
    "JOIN users u ON u.id = r.user_id LEFT JOIN purchase_orders o ON o.id = r.order_id "
    "LEFT JOIN receipt_ends e ON e.receipt_id = r.id LEFT JOIN documents d ON d.id = e.document_id "
)


@router.get("/api/receipts")
def receipts(start: date, end: date, caller: See):
    """Everything that waits for its bill, and what came in this period."""
    return caller.db.execute(
        LISTING + "WHERE e.receipt_id IS NULL OR (r.at >= %s AND r.at < %s) "
        "ORDER BY (e.receipt_id IS NULL) DESC, r.at DESC", between(start, end)).fetchall()


def lines_of(caller: Caller, receipt_id: UUID) -> list[dict]:
    return caller.db.execute(
        "SELECT l.line, l.item_id, l.name, l.unit, l.qty, l.cost, l.batch_id, coalesce(b.number, '') AS batch, b.expires "
        "FROM receipt_lines l LEFT JOIN batches b ON b.id = l.batch_id WHERE l.receipt_id = %s ORDER BY l.line",
        (receipt_id,)).fetchall()


@router.get("/api/receipts/{receipt_id}")
def receipt(receipt_id: UUID, caller: See):
    found = caller.db.execute(LISTING + "WHERE r.id = %s", (receipt_id,)).fetchone()
    if not found:
        raise HTTPException(404, "Not found")
    return found | {"lines": lines_of(caller, receipt_id)}


@router.post("/api/receipts", status_code=201)
def add_receipt(body: Receipt, caller: Edit):
    request_hash = fingerprint(body)
    lock(caller, body.id)
    with every_store(caller):
        old = caller.db.execute("SELECT id, number, request_hash FROM receipts WHERE id = %s", (body.id,)).fetchone()
    if old:
        if old.pop("request_hash") != request_hash:
            raise HTTPException(409, "Something different was already saved with this ID")
        return old
    find_party(caller, body.supplier_id, "supplier")
    store = one_store(caller)
    if body.order_id and not caller.db.execute(
        "SELECT 1 FROM purchase_orders WHERE id = %s AND supplier_id = %s AND store_id = %s",
        (body.order_id, body.supplier_id, store)).fetchone():
        raise HTTPException(404, "This supplier and store have no such purchase order")
    items = {row["id"]: row for row in caller.db.execute(
        "SELECT id, name, unit, cost, price, mrp, tracks_batches, is_service FROM items WHERE id = ANY(%s)",
        ([line.item_id for line in body.lines],))}
    if any(line.item_id not in items or items[line.item_id]["is_service"] for line in body.lines):
        raise HTTPException(422, "An item is unknown or has no stock")
    now = datetime.now(UTC)
    number = next_number(caller, "GR", now)
    caller.db.execute(
        "INSERT INTO receipts (id, business_id, store_id, number, supplier_id, challan, order_id, note, user_id, at, request_hash) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (body.id, caller.business_id, store, number, body.supplier_id, body.challan, body.order_id, body.note,
         caller.user_id, now, request_hash))
    moves = []
    for place, line in enumerate(body.lines, start=1):
        item = items[line.item_id]
        cost = item["cost"] if line.cost is None else line.cost
        batch = batch_for(caller, line.item_id, line.batch, item["price"], item["mrp"]) if (
            item["tracks_batches"] and line.batch) else None
        caller.db.execute(
            "INSERT INTO receipt_lines VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (caller.business_id, body.id, place, line.item_id, item["name"], item["unit"], line.qty, cost, batch))
        moves.append(stock.Move(line.item_id, line.qty, batch, line=place, cost=cost))
    stock.enter(caller, store, "receipt", moves, receipt_id=body.id, note=f"{number}, waits for the bill", at=now)
    return {"id": body.id, "number": number}


def take_out(caller: Caller, receipt_id: UUID, supplier: UUID | None = None) -> dict:
    """Undo a receipt's stock. The bill then brings the goods in again, and settles what they
    cost. Goods that go back leave at the cost they came in at."""
    lock(caller, receipt_id)
    found = receipt(receipt_id, caller)
    if found["state"] != "waiting":
        raise HTTPException(409, f"{found['number']} is already finished")
    if supplier and found["supplier_id"] != supplier:
        raise HTTPException(422, f"{found['number']} came from another supplier")
    stock.enter(
        caller, found["store_id"], "receipt_end",
        [stock.Move(one["item_id"], -one["qty"], one["batch_id"], line=one["line"],
                    cost=None if supplier else one["cost"]) for one in found["lines"]],
        receipt_id, receipt_id=receipt_id, note=found["number"])
    return found


def finish(caller: Caller, receipt_id: UUID, document_id: UUID | None) -> None:
    caller.db.execute(
        "INSERT INTO receipt_ends (receipt_id, business_id, document_id, user_id) VALUES (%s, %s, %s, %s)",
        (receipt_id, caller.business_id, document_id, caller.user_id))


@router.post("/api/receipts/{receipt_id}/send-back", status_code=204)
def send_back(receipt_id: UUID, caller: Edit):
    """The goods went back, or the receipt was a mistake."""
    take_out(caller, receipt_id)
    finish(caller, receipt_id, None)
