"""A store asks another store for goods. What it sends is an ordinary transfer."""

from datetime import UTC, date, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core import Caller, between, every_store, fingerprint, lock, needs, one_store
from app.documents import next_number
from app.fields import Note, Qty

router = APIRouter()

See = Annotated[Caller, needs("stock.transfers.view")]
Edit = Annotated[Caller, needs("stock.transfers.edit")]


class RequestLine(BaseModel):
    item_id: UUID
    qty: Qty


class StockRequest(BaseModel):
    id: UUID
    from_store: UUID
    needed: date | None = None
    note: Note = ""
    lines: Annotated[list[RequestLine], Field(min_length=1, max_length=500)]


# What was sent for each line. A cancelled transfer was not sent.
LINES = (
    "SELECT l.*, coalesce((SELECT sum(x.qty) FROM transfers t JOIN transfer_lines x ON x.transfer_id = t.id "
    "  WHERE t.request_id = l.request_id AND x.item_id = l.item_id AND NOT EXISTS "
    "    (SELECT FROM transfer_receipts c WHERE c.transfer_id = t.id AND c.cancelled)), 0)::bigint AS sent "
    "FROM stock_request_lines l"
)
# What was asked for and not sent yet, by item and pair of stores.
ASKED = (
    f"SELECT r.from_store, r.to_store, l.item_id, l.qty - l.sent AS qty FROM ({LINES}) l "
    "JOIN stock_requests r ON r.id = l.request_id WHERE l.sent < l.qty "
    "AND NOT EXISTS (SELECT FROM stock_request_ends e WHERE e.request_id = r.id)"
)
LISTING = (
    "SELECT r.id, r.number, r.at, r.needed, r.note, r.from_store, r.to_store, f.name AS from_name, t.name AS to_name, "
    "  u.name AS made_by, CASE WHEN x.missing = 0 THEN 'sent' WHEN e.request_id IS NOT NULL THEN 'closed' "
    "    WHEN x.sent > 0 THEN 'partly' ELSE 'open' END AS state "
    "FROM stock_requests r JOIN stores f ON f.id = r.from_store JOIN stores t ON t.id = r.to_store "
    "JOIN users u ON u.id = r.user_id LEFT JOIN stock_request_ends e ON e.request_id = r.id "
    f"CROSS JOIN LATERAL (SELECT count(*) FILTER (WHERE sent < qty) AS missing, sum(sent) AS sent FROM ({LINES} "
    "  WHERE l.request_id = r.id) y) x "
)


@router.get("/api/stock-requests")
def stock_requests(start: date, end: date, caller: See):
    return caller.db.execute(
        f"SELECT * FROM ({LISTING}) r WHERE state IN ('open', 'partly') OR (at >= %s AND at < %s) "
        "ORDER BY state IN ('open', 'partly') DESC, at DESC", between(start, end)).fetchall()


@router.get("/api/stock-requests/{request_id}")
def stock_request(request_id: UUID, caller: See):
    found = caller.db.execute(LISTING + "WHERE r.id = %s", (request_id,)).fetchone()
    if not found:
        raise HTTPException(404, "Not found")
    found["lines"] = caller.db.execute(
        f"SELECT line, item_id, name, unit, qty, sent FROM ({LINES} WHERE l.request_id = %s) x ORDER BY line",
        (request_id,)).fetchall()
    return found


@router.post("/api/stock-requests", status_code=201)
def ask(body: StockRequest, caller: Edit):
    request_hash = fingerprint(body)
    lock(caller, body.id)
    with every_store(caller):
        old = caller.db.execute(
            "SELECT id, number, request_hash FROM stock_requests WHERE id = %s", (body.id,)).fetchone()
    if old:
        if old.pop("request_hash") != request_hash:
            raise HTTPException(409, "Something different was already saved with this ID")
        return old
    store = one_store(caller)
    if store == body.from_store:
        raise HTTPException(422, "Choose a different store to ask")
    if not caller.db.execute("SELECT 1 FROM stores WHERE id = %s", (body.from_store,)).fetchone():
        raise HTTPException(404, "No such store")
    items = {row["id"]: row for row in caller.db.execute(
        "SELECT id, name, unit FROM items WHERE NOT is_service AND id = ANY(%s)", ([one.item_id for one in body.lines],))}
    if len(items) < len(body.lines):
        raise HTTPException(422, "An item is unknown, has no stock or is listed twice")
    number = next_number(caller, "SR", datetime.now(UTC))
    caller.db.execute(
        "INSERT INTO stock_requests (id, business_id, number, from_store, to_store, needed, note, user_id, request_hash) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (body.id, caller.business_id, number, body.from_store, store, body.needed, body.note, caller.user_id, request_hash))
    with caller.db.cursor() as cursor:
        cursor.executemany("INSERT INTO stock_request_lines VALUES (%s, %s, %s, %s, %s, %s, %s)", [
            (caller.business_id, body.id, place, one.item_id, items[one.item_id]["name"], items[one.item_id]["unit"], one.qty)
            for place, one in enumerate(body.lines, start=1)])
    return {"id": body.id, "number": number}


class Close(BaseModel):
    note: Note = ""


@router.post("/api/stock-requests/{request_id}/close", status_code=204)
def close(request_id: UUID, body: Close, caller: Edit):
    """Nothing more will be sent, or it is not needed any more."""
    stock_request(request_id, caller)
    caller.db.execute(
        "INSERT INTO stock_request_ends (request_id, business_id, note, user_id) VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING",
        (request_id, caller.business_id, body.note, caller.user_id))
