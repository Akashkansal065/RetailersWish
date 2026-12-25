"""Moving stock from one store to another.

Sending takes the stock out of the first store. Receiving puts what arrived into
the second. Between stores of one GSTIN no tax is charged. Between two GSTINs the law sees a
sale (Schedule I of the CGST Act), so the transfer is an invoice with GST on the cost of the goods.
The receiving store can claim that GST in full, which is why the cost will do as the value (rule 28).
"""

from datetime import UTC, date, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app import stock
from app.core import (
    IST,
    Caller,
    between,
    every_store,
    fingerprint,
    lock,
    needs,
    one_store,
    refuse_locked,
    today,
)
from app.documents import next_number
from app.fields import Note, Qty
from app.registrations import of_store
from app.taxes import Tax, on_top, times

router = APIRouter()

See = Annotated[Caller, needs("stock.transfers.view")]
Edit = Annotated[Caller, needs("stock.transfers.edit")]


class TransferLine(BaseModel):
    item_id: UUID
    qty: Qty


class Transfer(BaseModel):
    id: UUID
    to_store: UUID
    lines: Annotated[list[TransferLine], Field(min_length=1, max_length=500)]
    note: Note = ""
    request_id: UUID | None = None  # what the other store asked for


LISTING = (
    "SELECT t.id, t.number, t.at, t.note, t.from_store, t.to_store, f.name AS from_name, "
    "       o.name AS to_name, t.gstin, t.to_gstin, u.name AS sent_by, r.at AS ended_at, r.note AS ended_note, "
    "       e.name AS ended_by, "
    "       CASE WHEN r.transfer_id IS NULL THEN 'on_the_way' "
    "            WHEN r.cancelled THEN 'cancelled' ELSE 'received' END AS state, "
    "       (SELECT coalesce(sum(l.qty - g.qty), 0) FROM transfer_lines l "
    "        JOIN transfer_receipt_lines g USING (transfer_id, line) "
    "        WHERE l.transfer_id = t.id)::bigint AS missing "
    "FROM transfers t JOIN stores f ON f.id = t.from_store JOIN stores o ON o.id = t.to_store "
    "JOIN users u ON u.id = t.user_id LEFT JOIN transfer_receipts r ON r.transfer_id = t.id "
    "LEFT JOIN users e ON e.id = r.user_id "
)


@router.get("/api/transfers")
def transfers(start: date, end: date, caller: See):
    """Everything still on the way, and what was sent in this period."""
    return caller.db.execute(
        LISTING + "WHERE r.transfer_id IS NULL OR (t.at >= %s AND t.at < %s) "
        "ORDER BY (r.transfer_id IS NULL) DESC, t.at DESC", between(start, end),
    ).fetchall()


@router.get("/api/transfers/{transfer_id}")
def transfer(transfer_id: UUID, caller: See):
    found = caller.db.execute(LISTING + "WHERE t.id = %s", (transfer_id,)).fetchone()
    if not found:
        raise HTTPException(404, "Not found")
    found["lines"] = caller.db.execute(
        "SELECT l.line, l.item_id, l.name, l.hsn, l.unit, l.qty, l.cost, g.qty AS received, "
        "  l.gst_bp, l.taxable, l.cgst, l.sgst, l.igst "
        "FROM transfer_lines l LEFT JOIN transfer_receipt_lines g USING (transfer_id, line) "
        "WHERE l.transfer_id = %s ORDER BY l.line", (transfer_id,),
    ).fetchall()
    if not caller.can("items.cost.view"):
        for line in found["lines"]:
            for part in ("cost", "gst_bp", *Tax._fields):
                del line[part]
    found["codes"] = caller.db.execute(
        "SELECT * FROM (SELECT DISTINCT ON (kind) kind, number, ack, day, qr FROM document_codes "
        "  WHERE transfer_id = %s ORDER BY kind, seq DESC) c WHERE number <> ''", (transfer_id,)).fetchall()
    return found


def move_all(caller: Caller, store: UUID, transfer_id: UUID, kind: str, moves: list) -> None:
    stock.enter(
        caller, store, kind, [stock.Move(item_id, qty) for item_id, qty in moves if qty],
        transfer_id if kind == "transfer_in" else None, transfer_id=transfer_id,
    )


@router.post("/api/transfers", status_code=201)
def send(body: Transfer, caller: Edit):
    request_hash = fingerprint(body)
    lock(caller, body.id)
    with every_store(caller):
        old = caller.db.execute(
            "SELECT id, number, request_hash FROM transfers WHERE id = %s", (body.id,)
        ).fetchone()
    if old:
        if old.pop("request_hash") != request_hash:
            raise HTTPException(409, "Something different was already saved with this ID")
        return old
    store = one_store(caller)
    if store == body.to_store:
        raise HTTPException(422, "Choose a different store to send to")
    if not caller.db.execute("SELECT 1 FROM stores WHERE id = %s", (body.to_store,)).fetchone():
        raise HTTPException(404, "No such store")
    items = {
        row["id"]: row for row in caller.db.execute(
            f"SELECT i.id, i.name, i.hsn, i.unit, i.gst_bp, {stock.AVERAGE} AS cost FROM items i WHERE NOT i.is_service AND id = ANY(%s)",
            ([line.item_id for line in body.lines],),
        )
    }
    if len(items) < len(body.lines):
        raise HTTPException(422, "An item is unknown, has no stock or is listed twice")
    if body.request_id and not caller.db.execute(
        "SELECT 1 FROM stock_requests WHERE id = %s AND from_store = %s AND to_store = %s",
        (body.request_id, store, body.to_store),
    ).fetchone():
        raise HTTPException(404, "These stores have no such request")
    taxed, taxes = gst_between(caller, store, body, items)
    number = next_number(caller, "TI", datetime.now(UTC), store) if taxed else next_number(caller, "T", datetime.now(UTC))
    caller.db.execute(
        "INSERT INTO transfers "
        "(id, business_id, number, from_store, to_store, note, user_id, request_hash, request_id, gstin, to_gstin) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (body.id, caller.business_id, number, store, body.to_store, body.note, caller.user_id,
         request_hash, body.request_id, *(taxed or (None, None))),
    )
    with caller.db.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO transfer_lines VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            [
                (caller.business_id, body.id, place, line.item_id, item["name"], item["hsn"],
                 item["unit"], line.qty, item["cost"], item["gst_bp"] if taxed else 0, *taxes[place - 1])
                for place, line in enumerate(body.lines, start=1)
                for item in [items[line.item_id]]
            ],
        )
    move_all(caller, store, body.id, "transfer_out", [(one.item_id, -one.qty) for one in body.lines])
    return {"id": body.id, "number": number}


def gst_between(caller: Caller, store: UUID, body: Transfer, items: dict) -> tuple[tuple[str, str] | None, list[Tax]]:
    """The two GSTINs when they differ, and the GST of each line."""
    here, there = of_store(caller, store), of_store(caller, body.to_store)
    none = [Tax(0, 0, 0, 0)] * len(body.lines)
    if here["gstin"] == there["gstin"]:
        return None, none
    away = here["state_code"] != there["state_code"]
    if caller.db.execute("SELECT gst_scheme FROM businesses").fetchone()["gst_scheme"] != "regular":
        if away:
            raise HTTPException(422, "Under the composition scheme goods may not be sold or sent to another state")
        return None, none
    refuse_locked(caller, today())
    if unknown := [items[line.item_id]["name"] for line in body.lines if items[line.item_id]["cost"] is None]:
        raise HTTPException(422, f"The two stores have different GSTINs, so this needs a tax invoice. Enter the cost first of {', '.join(unknown[:5])}")
    return (here["gstin"], there["gstin"]), [
        on_top(times(items[line.item_id]["cost"], line.qty), items[line.item_id]["gst_bp"], away) for line in body.lines]


class ReceivedLine(BaseModel):
    line: int
    qty: Annotated[int, Field(ge=0)]


class Receipt(BaseModel):
    lines: Annotated[list[ReceivedLine], Field(max_length=500)] = []
    note: Note = ""


def open_transfer(caller: Caller, transfer_id: UUID) -> dict:
    lock(caller, transfer_id)
    found = transfer(transfer_id, caller)
    if found["state"] != "on_the_way":
        raise HTTPException(409, f"This transfer was already {found['state']}")
    return found


def finish(caller: Caller, transfer_id: UUID, cancelled: bool, note: str) -> None:
    caller.db.execute(
        "INSERT INTO transfer_receipts (transfer_id, business_id, cancelled, note, user_id) "
        "VALUES (%s, %s, %s, %s, %s)",
        (transfer_id, caller.business_id, cancelled, note, caller.user_id),
    )


@router.post("/api/transfers/{transfer_id}/receive", status_code=204)
def receive(transfer_id: UUID, body: Receipt, caller: Edit):
    """Lines that are not mentioned arrived in full."""
    found = open_transfer(caller, transfer_id)
    if caller.store and caller.store != found["to_store"]:
        raise HTTPException(403, f"Only {found['to_name']} can receive this transfer")
    arrived = {one.line: one.qty for one in body.lines}
    if not set(arrived) <= {line["line"] for line in found["lines"]}:
        raise HTTPException(422, "That line is not on the transfer")
    counted = []
    for line in found["lines"]:
        qty = arrived.get(line["line"], line["qty"])
        if qty > line["qty"]:
            raise HTTPException(422, f"More {line['name']} arrived than was sent. Check the count.")
        counted.append((line, qty))
    finish(caller, transfer_id, False, body.note)
    with caller.db.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO transfer_receipt_lines VALUES (%s, %s, %s, %s)",
            [(caller.business_id, transfer_id, line["line"], qty) for line, qty in counted],
        )
    move_all(caller, found["to_store"], transfer_id, "transfer_in",
             [(line["item_id"], qty) for line, qty in counted])


@router.post("/api/transfers/{transfer_id}/cancel", status_code=204)
def cancel(transfer_id: UUID, caller: Edit):
    """Put everything back in the store that sent it."""
    found = open_transfer(caller, transfer_id)
    if caller.store and caller.store != found["from_store"]:
        raise HTTPException(403, f"Only {found['from_name']} can cancel this transfer")
    if found["gstin"]:
        sent = found["at"].astimezone(IST).date()
        if (sent.year, sent.month) != (today().year, today().month):
            raise HTTPException(409, "This invoice belongs to an earlier month, whose GST return may be filed. Receive the goods, and then send them back.")
        refuse_locked(caller, sent)
        if any(code["kind"] == "einvoice" for code in found["codes"]):
            raise HTTPException(409, "It has an e-invoice. Cancel that on the portal and take its number out here first, or receive the goods and send them back.")
    finish(caller, transfer_id, True, "")
    move_all(caller, found["from_store"], transfer_id, "transfer_in",
             [(line["item_id"], line["qty"]) for line in found["lines"]])
