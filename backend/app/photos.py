"""Photos of items for the online page. The browser makes them small before it sends them."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from psycopg import Connection
from psycopg.errors import ForeignKeyViolation

from app.core import Caller, needs
from app.db import transaction
from app.fields import ShopCode
from app.online import SOLD, enter_shop

router = APIRouter()

MOST = 400_000  # bytes
# What the first bytes say, whatever the browser calls the file.
KINDS = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG\r\n\x1a\n": "image/png"}


def kind_of(data: bytes) -> str | None:
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return next((kind for start, kind in KINDS.items() if data.startswith(start)), None)


def answer(db: Connection, item_id: UUID, where: str = "") -> Response:
    row = db.execute(
        f"SELECT f.type, f.data FROM item_photos f JOIN items i ON i.id = f.item_id CROSS JOIN businesses b "
        f"WHERE f.item_id = %s {where}", (item_id,)).fetchone()
    if not row:
        raise HTTPException(404, "No photo")
    # The address changes with the photo, so a browser may keep it.
    return Response(bytes(row["data"]), media_type=row["type"], headers={"Cache-Control": "public, max-age=604800"})


@router.get("/api/items/{item_id}/photo")
def photo(item_id: UUID, caller: Annotated[Caller, needs("items.list.view")]):
    return answer(caller.db, item_id)


@router.get("/api/shop/{code}/photos/{item_id}")
def shop_photo(code: ShopCode, item_id: UUID, request: Request):
    with transaction(request.app.state.pool) as db:
        enter_shop(db, code)
        return answer(db, item_id, f"AND {SOLD}")


@router.put("/api/items/{item_id}/photo", status_code=204)
async def set_photo(item_id: UUID, request: Request, caller: Annotated[Caller, needs("items.list.edit")]):
    data = b""
    async for part in request.stream():
        data += part
        if len(data) > MOST:
            raise HTTPException(413, "The photo is too large")
    await run_in_threadpool(save, caller, item_id, data)


def save(caller: Caller, item_id: UUID, data: bytes) -> None:
    if not (kind := kind_of(data)):
        raise HTTPException(422, "Use a JPEG, PNG or WebP photo")
    try:
        caller.db.execute(
            "INSERT INTO item_photos (item_id, business_id, type, data) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (item_id) DO UPDATE SET type = excluded.type, data = excluded.data, changed_at = now()",
            (item_id, caller.business_id, kind, data))
    except ForeignKeyViolation:
        raise HTTPException(404, "No such item") from None


@router.delete("/api/items/{item_id}/photo", status_code=204)
def drop_photo(item_id: UUID, caller: Annotated[Caller, needs("items.list.edit")]):
    caller.db.execute("DELETE FROM item_photos WHERE item_id = %s", (item_id,))
