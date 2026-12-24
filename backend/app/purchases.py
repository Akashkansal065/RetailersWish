"""Supplier bills and goods sent back to suppliers."""

from datetime import UTC, date, datetime, time
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app import documents, serials
from app.core import (
    IST,
    Caller,
    between,
    every_store,
    financial_year,
    fingerprint,
    lock,
    locked_until,
    needs,
    one_store,
    today,
)
from app.documents import Line
from app.fields import MAX_AMOUNT, Free, Note, Paise, Qty
from app.money import Payment, record
from app.parties import add_entry, find_party
from app.sales import ReturnLine
from app.serials import Serials
from app.stock import NewBatch, batch_for
from app.taxes import divide, on_top, times

router = APIRouter()

See = Annotated[Caller, needs("purchases.bills.view")]
Edit = Annotated[Caller, needs("purchases.bills.edit")]


class PurchaseLine(BaseModel):
    item_id: UUID
    qty: Qty
    free: Free = 0  # such as the one in 10 + 1
    price: Paise  # of one unit, before tax
    discount: Annotated[int, Field(ge=0, le=MAX_AMOUNT)] = 0
    gst_bp: Annotated[int, Field(ge=0, le=10000)]
    new_price: Paise | None = None  # also change the item's selling price
    new_mrp: Paise | None = None
    batch: NewBatch | None = None
    serials: Serials = []


class Purchase(BaseModel):
    id: UUID
    supplier_id: UUID
    supplier_ref: Annotated[str, Field(min_length=1, max_length=60)]
    supplier_date: date
    interstate: bool = False
    lines: Annotated[list[PurchaseLine], Field(min_length=1, max_length=1000)]
    total: Annotated[int, Field(ge=0, le=MAX_AMOUNT)]  # as printed on the supplier's bill
    payments: Annotated[list[Payment], Field(max_length=6)] = []
    note: Note = ""
    order_id: UUID | None = None  # the purchase order that these goods came on


@router.get("/api/purchases")
def purchases(start: date, end: date, caller: See):
    return caller.db.execute(
        "SELECT d.id, d.kind, d.number, d.at, d.party_name, d.supplier_ref, d.supplier_date, "
        "       d.total, d.note, u.name AS made_by, o.number AS original_number, "
        "       s.name AS store "
        "FROM documents d JOIN users u ON u.id = d.user_id JOIN stores s ON s.id = d.store_id "
        "LEFT JOIN documents o ON o.id = d.original_id "
        f"WHERE d.kind IN {documents.PURCHASE_KINDS} AND d.at >= %s AND d.at < %s "
        "ORDER BY d.at DESC", between(start, end),
    ).fetchall()


@router.get("/api/purchases/{purchase_id}")
def purchase(purchase_id: UUID, caller: See):
    return documents.load(caller, purchase_id, "purchase")


@router.get("/api/purchase-returns/{return_id}")
def purchase_return(return_id: UUID, caller: See):
    return documents.load(
        caller, return_id, "purchase_return", "purchase_credit", "purchase_debit"
    )


@router.post("/api/purchases", status_code=201)
def add_purchase(body: Purchase, caller: Edit):
    request_hash = fingerprint(body)
    if done := documents.saved_before(caller, body.id, request_hash):
        return done
    supplier = find_party(caller, body.supplier_id, "supplier")
    with every_store(caller):
        refuse_second_entry(caller, body)
    business = caller.db.execute("SELECT gst_scheme FROM businesses").fetchone()
    items = {
        row["id"]: row for row in caller.db.execute(
            "SELECT id, name, hsn, unit, cost, price, mrp, tracks_batches, tracks_serials "
            "FROM items WHERE id = ANY(%s)",
            ([line.item_id for line in body.lines],),
        )
    }
    lines = []
    for number, line in enumerate(body.lines, start=1):
        item = items.get(line.item_id)
        if not item:
            raise HTTPException(422, f"Line {number} has an unknown item")
        if line.free and item["tracks_serials"]:
            raise HTTPException(422, f"Enter the free {item['name']} on its own line, at no price")
        gross = times(line.price, line.qty)
        if line.discount > gross:
            raise HTTPException(422, f"The discount on {item['name']} is more than its price")
        tax = on_top(gross - line.discount, line.gst_bp, body.interstate)
        # Only a regular GST shop gets the tax back. For others it is part of the cost.
        spent = tax.taxable if business["gst_scheme"] == "regular" else tax.total
        batch = None
        if item["tracks_batches"] and line.batch:
            price = item["price"] if line.new_price is None else line.new_price
            mrp = item["mrp"] if line.new_mrp is None else line.new_mrp
            batch = batch_for(caller, line.item_id, line.batch, price, mrp)
        lines.append(Line(
            number, line.item_id, item["name"], item["hsn"], item["unit"], line.gst_bp, line.qty,
            line.price, line.discount, tax, divide(spent * 1000, line.qty + line.free), batch,
            free=line.free,
        ))
    difference = body.total - sum(line.tax.total for line in lines)
    if abs(difference) > 1000:
        raise HTTPException(
            422, f"The lines add up to ₹{(body.total - difference) / 100:.2f}, but the bill's total "
            f"is ₹{body.total / 100:.2f}. Up to ₹10 is accepted as rounding.",
        )

    store, now = one_store(caller), datetime.now(UTC)
    if body.order_id and not caller.db.execute(
        "SELECT 1 FROM purchase_orders WHERE id = %s AND supplier_id = %s AND store_id = %s",
        (body.order_id, body.supplier_id, store),
    ).fetchone():
        raise HTTPException(404, "This supplier and store have no such purchase order")
    update_items(caller, body, lines, items)  # First, so that the stock comes in at the new cost.
    saved = documents.save(caller, {
        "id": body.id, "store_id": store, "kind": "purchase",
        "number": documents.next_number(caller, "P", now), "at": now,
        "party_id": supplier["id"], "party_name": supplier["name"],
        "party_gstin": supplier["gstin"], "gst_scheme": business["gst_scheme"],
        "supplier_ref": body.supplier_ref.strip(), "supplier_date": body.supplier_date,
        # That month's GST may be filed already, so a late bill counts from today.
        "tax_day": today() if (last := locked_until(caller)) and body.supplier_date <= last else None,
        "round_off": difference, "note": body.note, "order_id": body.order_id, "request_hash": request_hash,
    }, lines)
    serials.receive(caller, body.id, lines, [line.serials for line in body.lines])
    paid = sum(payment.amount for payment in body.payments)
    if paid > body.total:
        raise HTTPException(422, "The payments are more than the total")
    for payment in body.payments:
        record(caller, store, payment.method, -payment.amount, "purchase", document_id=body.id)
    if paid < body.total:
        add_entry(caller, supplier["id"], body.total - paid, "document", document_id=body.id)
    return saved


def refuse_second_entry(caller: Caller, body: Purchase) -> None:
    """The same supplier bill entered twice would double the stock and the dues."""
    lock(caller, body.supplier_id)
    year = financial_year(datetime.combine(body.supplier_date, time(12), IST))
    earlier = caller.db.execute(
        "SELECT d.number, d.supplier_date FROM documents d "
        "WHERE d.party_id = %s AND d.kind = 'purchase' AND lower(d.supplier_ref) = lower(%s) "
        # A bill that was sent back in full was a mistake, and may be entered again.
        "  AND d.total > " + documents.TAKEN_OFF,
        (body.supplier_id, body.supplier_ref.strip()),
    ).fetchall()
    for row in earlier:
        if financial_year(datetime.combine(row["supplier_date"], time(12), IST)) == year:
            raise HTTPException(409, f"This supplier bill is already entered as {row['number']}")


def update_items(caller: Caller, body: Purchase, lines: list[Line], items: dict) -> None:
    for asked, line in zip(body.lines, lines, strict=True):
        item = items[line.item_id]
        new = {"cost": line.cost, "price": item["price"], "mrp": item["mrp"]}
        if asked.new_price is not None:
            new["price"] = asked.new_price
        if asked.new_mrp is not None:
            new["mrp"] = asked.new_mrp
        if (new["price"], new["mrp"]) != (item["price"], item["mrp"]) and not caller.can(
            "items.list.edit"
        ):
            raise HTTPException(403, "Your role does not allow changing selling prices")
        if new != {key: item[key] for key in new}:
            caller.db.execute(
                "UPDATE items SET cost = %s, price = %s, mrp = %s WHERE id = %s",
                (*new.values(), line.item_id),
            )
            item.update(new)


class PurchaseReturn(BaseModel):
    id: UUID
    purchase_id: UUID
    lines: Annotated[list[ReturnLine], Field(min_length=1, max_length=1000)]
    note: Note = ""


@router.post("/api/purchase-returns", status_code=201)
def add_purchase_return(body: PurchaseReturn, caller: Edit):
    """Send goods back. The amount comes off what the shop owes the supplier."""
    request_hash = fingerprint(body)
    if done := documents.saved_before(caller, body.id, request_hash):
        return done
    lock(caller, body.purchase_id)
    original = caller.db.execute(
        "SELECT * FROM documents WHERE id = %s AND kind = 'purchase'", (body.purchase_id,)
    ).fetchone()
    if not original:
        raise HTTPException(404, "No such purchase")
    lines, rounding = documents.lines_to_return(
        caller, original, {one.line: one.qty for one in body.lines}
    )
    now = datetime.now(UTC)
    saved = documents.save(caller, {
        "id": body.id, "store_id": original["store_id"], "kind": "purchase_return",
        "number": documents.next_number(caller, "DN", now), "at": now,
        "party_id": original["party_id"], "party_name": original["party_name"],
        "party_gstin": original["party_gstin"], "gst_scheme": original["gst_scheme"],
        "original_id": original["id"], "supplier_ref": original["supplier_ref"],
        "round_off": rounding, "note": body.note, "request_hash": request_hash,
    }, lines)
    serials.give_back(
        caller, body.id, original["id"], lines, {one.line: one.serials for one in body.lines}, False
    )
    if saved["total"]:
        add_entry(caller, original["party_id"], -saved["total"], "document", document_id=body.id)
    return saved
