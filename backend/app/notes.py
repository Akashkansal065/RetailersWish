"""Credit and debit notes that correct a value without moving goods, such as a wrong
price, a discount given later, or a short delivery that was billed in full."""

from datetime import UTC, date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app import approvals, documents
from app.core import IST, Caller, fingerprint, lock, needs, today
from app.documents import Line
from app.fields import MAX_AMOUNT, Note
from app.loyalty import take_back_points
from app.money import Payment, record
from app.parties import add_entry
from app.taxes import Tax, inside, on_top, rupees
from app.vouchers import Credit, issue

router = APIRouter()

NUMBERS = {
    "sale_credit": "CN", "sale_debit": "SD", "purchase_credit": "DN", "purchase_debit": "PD",
}


class NoteLine(BaseModel):
    line: int
    # Of a customer's bill with tax, and of a supplier's bill before tax.
    amount: Annotated[int, Field(gt=0, le=MAX_AMOUNT)]


class ValueNote(BaseModel):
    id: UUID
    original_id: UUID
    change: Literal["less", "more"]
    lines: Annotated[list[NoteLine], Field(min_length=1, max_length=500)]
    # Money given back or received now. The rest goes to the dues.
    payments: Annotated[list[Payment], Field(max_length=6)] = []
    credit: Credit | None = None
    note: Annotated[Note, Field(min_length=1)]


def cut_off(at: datetime) -> date:
    """After this day a credit note no longer lowers the GST on a bill (section 34(2))."""
    local = at.astimezone(IST)
    return date(local.year + (1 if local.month >= 4 else 0), 11, 30)


def late_flags(original: dict, lines: list[Line]) -> list[str]:
    taxed = any(line.tax.total > line.tax.taxable for line in lines)
    return [documents.LATE] if taxed and today() > cut_off(original["at"]) else []


def approve_refund(caller: Caller, kind: str, body: BaseModel, original: dict, total: int) -> None:
    """From the owner's limit on, a second person has to agree to a return or credit note."""
    limit = caller.db.execute("SELECT return_limit FROM businesses").fetchone()["return_limit"]
    if limit is not None and total > limit:
        what = "Return" if kind == "return" else "Credit note"
        party = f" to {original['party_name']}" if original["party_name"] else ""
        text = f"{what} of {rupees(total)}{party} on bill {original['number']}"
        approvals.require(caller, kind, body, text + (f". Reason: {body.note}" if body.note else ""),
                          total, store=original["store_id"], party=original["party_id"])


def give_back(caller: Caller, saved: dict, original: dict, payments: list, credit, points: int = 0) -> None:
    """Refund a customer: money now, store credit, and the rest off their dues. points is the
    part that went back as points already."""
    given = sum(one.amount for one in payments) + (credit.amount if credit else 0) + points
    if given > saved["total"]:
        raise HTTPException(422, "The refund is more than the credit note" if not points else
                            f"₹{points / 100:.2f} of this was paid with points and goes back as points")
    for one in payments:
        record(caller, original["store_id"], one.method, -one.amount, "refund",
               document_id=saved["id"])
    if credit:
        issue(caller, credit, "credit", original["party_name"], saved["id"])
    if given < saved["total"]:
        if not original["party_id"]:
            raise HTTPException(422, "This bill has no customer, so refund the full amount")
        add_entry(caller, original["party_id"], given - saved["total"], "document",
                  document_id=saved["id"])


def save_note(caller: Caller, body: ValueNote, side: Literal["sale", "purchase"]) -> dict:
    request_hash = fingerprint(body)
    if done := documents.saved_before(caller, body.id, request_hash):
        return done
    lock(caller, body.original_id)
    original = caller.db.execute(
        "SELECT * FROM documents WHERE id = %s AND kind = %s", (body.original_id, side)
    ).fetchone()
    if not original:
        raise HTTPException(404, "No such bill")
    kind = f"{side}_{'credit' if body.change == 'less' else 'debit'}"
    rows = {row["line"]: row for row in documents.lines_left(caller, original["id"])}
    if len({one.line for one in body.lines}) < len(body.lines) or not all(
        one.line in rows for one in body.lines
    ):
        raise HTTPException(422, "A line is unknown or listed twice")
    lines = []
    for one in body.lines:
        row = rows[one.line]
        left = Tax(*(row[part] - row[f"r_{part}"] for part in Tax._fields))
        most = left.total if side == "sale" else left.taxable
        if kind.endswith("credit") and one.amount > most:
            raise HTTPException(409, f"Only ₹{most / 100:.2f} is left on {row['name']}")
        if kind.endswith("credit") and one.amount == most:
            tax = left
        else:
            tax = (inside if side == "sale" else on_top)(
                one.amount, row["gst_bp"], original["igst"] > 0
            )
        lines.append(Line(
            one.line, row["item_id"], row["name"], row["hsn"], row["unit"], row["gst_bp"],
            0, one.amount, 0, tax, row["cost"],
        ))
    if kind == "sale_credit":
        approve_refund(caller, "note", body, original, sum(line.tax.total for line in lines))
    now = datetime.now(UTC)
    saved = documents.save(caller, {
        "id": body.id, "store_id": original["store_id"], "kind": kind,
        "number": documents.next_number(caller, NUMBERS[kind], now, original["store_id"]), "at": now,
        "party_id": original["party_id"], "party_name": original["party_name"],
        "party_gstin": original["party_gstin"], "place": original["place"],
        "gst_scheme": original["gst_scheme"], "original_id": original["id"],
        "supplier_ref": original["supplier_ref"], "round_off": 0, "note": body.note,
        "flags": late_flags(original, lines) if kind == "sale_credit" else [],
        "request_hash": request_hash,
    }, lines)
    if kind == "sale_credit":
        give_back(caller, saved, original, body.payments, body.credit)
        take_back_points(caller, original, body.id)
        return saved
    if body.credit:
        raise HTTPException(422, "Store credit is only for a customer's credit note")
    # What the customer still has to pay, or how the balance with the supplier changes.
    paid = sum(one.amount for one in body.payments)
    if paid > saved["total"]:
        raise HTTPException(422, "The payments are more than the total")
    if side == "sale" and paid < saved["total"] and not original["party_id"]:
        raise HTTPException(422, "This bill has no customer, so take the full amount now")
    received = kind != "purchase_debit"
    for one in body.payments:
        record(caller, original["store_id"], one.method, one.amount if received else -one.amount,
               side, document_id=body.id)
    if paid < saved["total"]:
        rest = saved["total"] - paid
        add_entry(caller, original["party_id"], -rest if kind == "purchase_credit" else rest,
                  "document", document_id=body.id)
    return saved


@router.post("/api/bill-notes", status_code=201)
@approvals.guarded("note", "billing.returns.edit")
def add_bill_note(body: ValueNote, caller: Annotated[Caller, needs("billing.returns.edit")]):
    return save_note(caller, body, "sale")


@router.post("/api/purchase-notes", status_code=201)
def add_purchase_note(body: ValueNote, caller: Annotated[Caller, needs("purchases.bills.edit")]):
    return save_note(caller, body, "purchase")
