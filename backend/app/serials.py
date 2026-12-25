"""Serial numbers, such as an IMEI, and the warranty that starts with a sale."""

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StringConstraints

from app.core import Caller, every_store, lock, needs
from app.fields import Note

router = APIRouter()

Serial = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
Serials = Annotated[list[Serial], Field(max_length=1000)]


def enter(caller: Caller, item_id: UUID, numbers: list[str], came_in: bool, **more) -> None:
    values = {"business_id": caller.business_id, "user_id": caller.user_id, "item_id": item_id,
              "came_in": came_in, **more}
    with caller.db.cursor() as cursor:
        cursor.executemany(
            f"INSERT INTO serial_moves (number, {', '.join(values)}) "
            f"VALUES (%s, {', '.join(['%s'] * len(values))})",
            [[number, *values.values()] for number in numbers],
        )


def in_stock(caller: Caller, item_id: UUID, numbers: list[str]) -> set[str]:
    """Which of these are in stock, in lower case."""
    lock(caller, f"serials:{item_id}")
    return {
        row["number"] for row in caller.db.execute(
            "SELECT DISTINCT ON (lower(number)) lower(number) AS number, came_in "
            "FROM serial_moves WHERE item_id = %s AND lower(number) = ANY(%s) "
            "ORDER BY lower(number), seq DESC", (item_id, [one.lower() for one in numbers]),
        ) if row["came_in"]
    }


def tracked(caller: Caller, items: list[UUID]) -> set[UUID]:
    return {
        row["id"] for row in caller.db.execute(
            "SELECT id FROM items WHERE tracks_serials AND id = ANY(%s)", (items,)
        )
    }


def check_count(name: str, numbers: list[str], qty: int) -> None:
    if len({one.lower() for one in numbers}) < len(numbers):
        raise HTTPException(422, f"A serial number of {name} is listed twice")
    if len(numbers) * 1000 != qty:
        raise HTTPException(422, f"Enter one serial number for each {name}")


def receive(caller: Caller, document_id: UUID, lines: list, numbers: list[list[str]]) -> None:
    """Pieces that a supplier delivered. Every one needs its number."""
    wanted = tracked(caller, [line.item_id for line in lines])
    for line, serials in zip(lines, numbers, strict=True):
        if line.item_id not in wanted:
            continue
        check_count(line.name, serials, line.qty)
        if twice := in_stock(caller, line.item_id, serials):
            raise HTTPException(409, f"Serial number {min(twice)} is already in stock")
        # Sold before the supplier's bill came: it is noted here, and stays sold.
        gone = {row["number"] for row in caller.db.execute(
            "SELECT lower(number) AS number FROM serial_moves WHERE item_id = %s AND lower(number) = ANY(%s) "
            "GROUP BY 1 HAVING count(*) FILTER (WHERE came_in) < count(*) FILTER (WHERE NOT came_in)",
            (line.item_id, [one.lower() for one in serials]))}
        for came_in in (True, False):
            enter(caller, line.item_id, [one for one in serials if (one.lower() not in gone) == came_in], came_in,
                  document_id=document_id, line=line.line)


def problems(caller: Caller, bill) -> list[str]:
    """What the owner should look at. The bill is already printed, so it is saved anyway."""
    flags = []
    wanted = tracked(caller, [line.item_id for line in bill.lines])
    for line in bill.lines:
        if line.item_id not in wanted:
            continue
        if len(line.serials) * 1000 != line.qty:
            flags.append(f"{line.name} was sold without all its serial numbers")
        have = in_stock(caller, line.item_id, line.serials)
        flags += [
            f"Serial number {one} was not in stock" for one in line.serials
            if one.lower() not in have
        ]
    return flags


def sell(caller: Caller, bill) -> None:
    for number, line in enumerate(bill.lines, start=1):
        if line.serials:
            enter(caller, line.item_id, line.serials, False,
                  document_id=bill.id, line=number, at=bill.at, user_id=bill.user_id)


def on_document(caller: Caller, document_id: UUID) -> dict[int, list[str]]:
    """The numbers on each line of a bill that have not come back."""
    rows = caller.db.execute(
        "SELECT s.line, s.number FROM serial_moves s WHERE s.document_id = %(id)s AND NOT EXISTS ("
        "  SELECT FROM serial_moves r JOIN documents d ON d.id = r.document_id "
        "  WHERE d.original_id = %(id)s AND r.line = s.line AND lower(r.number) = lower(s.number)) "
        "ORDER BY s.seq", {"id": document_id},
    ).fetchall()
    found: dict[int, list[str]] = {}
    for row in rows:
        found.setdefault(row["line"], []).append(row["number"])
    return found


def give_back(
    caller: Caller, document_id: UUID, original_id: UUID, lines: list, numbers: dict[int, list[str]],
    came_in: bool,
) -> None:
    """Pieces that return to the shop, or go back to the supplier."""
    there = on_document(caller, original_id)
    for line in lines:
        left = there.get(line.line, [])
        if not left:
            continue
        chosen = numbers.get(line.line) or (left if len(left) * 1000 == line.qty else [])
        check_count(line.name, chosen, line.qty)
        names = {one.lower(): one for one in left}
        for one in chosen:
            if one.lower() not in names:
                raise HTTPException(422, f"Serial number {one} is not on this bill")
        if not came_in:
            have = in_stock(caller, line.item_id, chosen)
            if gone := [one for one in chosen if one.lower() not in have]:
                raise HTTPException(409, f"Serial number {gone[0]} is not in stock")
        enter(caller, line.item_id, [names[one.lower()] for one in chosen], came_in,
              document_id=document_id, line=line.line)


def for_counter(caller: Caller) -> list[dict]:
    return caller.db.execute(
        "SELECT item_id, number FROM (SELECT DISTINCT ON (s.item_id, lower(s.number)) "
        "  s.item_id, s.number, s.came_in FROM serial_moves s JOIN items i ON i.id = s.item_id "
        "  WHERE i.active AND i.tracks_serials ORDER BY s.item_id, lower(s.number), s.seq DESC) n "
        "WHERE came_in"
    ).fetchall()


@router.get("/api/serials")
def find_serial(number: Serial, caller: Annotated[Caller, needs("stock.serials.view")]):
    """The whole story of a number, for a warranty claim. Covers every store."""
    with every_store(caller):
        return caller.db.execute(
            "SELECT s.seq, s.item_id, i.name AS item, s.number, s.came_in, s.at, s.note, "
            "       d.kind, d.number AS document, d.party_name, p.phone, t.name AS store, "
            "       u.name AS by, CASE WHEN d.kind = 'sale' AND i.warranty_months > 0 THEN "
            "         ((d.at AT TIME ZONE 'Asia/Kolkata') + make_interval(months => "
            "          i.warranty_months))::date END AS warranty "
            "FROM serial_moves s JOIN items i ON i.id = s.item_id JOIN users u ON u.id = s.user_id "
            "LEFT JOIN documents d ON d.id = s.document_id LEFT JOIN parties p ON p.id = d.party_id "
            "LEFT JOIN stores t ON t.id = d.store_id "
            "WHERE lower(s.number) = lower(%s) ORDER BY i.name, s.seq DESC", (number,),
        ).fetchall()


class SerialChange(BaseModel):
    item_id: UUID
    numbers: Annotated[Serials, Field(min_length=1)]
    came_in: bool
    note: Annotated[Note, Field(min_length=1)]


@router.post("/api/serials", status_code=204)
def change_serials(body: SerialChange, caller: Annotated[Caller, needs("stock.serials.edit")]):
    """Numbers of goods that were here before this system, or that were lost. The stock
    quantity is corrected separately."""
    if not tracked(caller, [body.item_id]):
        raise HTTPException(422, "Turn on serial numbers for this item first")
    have = in_stock(caller, body.item_id, body.numbers)
    # Numbers that are already right are left alone, so sending this twice does no harm.
    numbers = {
        one.lower(): one for one in body.numbers if (one.lower() in have) != body.came_in
    }
    enter(caller, body.item_id, list(numbers.values()), body.came_in, note=body.note,
          at=datetime.now(UTC))
