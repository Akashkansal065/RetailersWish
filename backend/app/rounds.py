"""Goods that go to customers every day, such as milk and newspapers.

A standing order says what a customer gets on which days. Only days that went differently
are written down. From time to time the days since the last bill go on a new one.
"""

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException
from psycopg.errors import CheckViolation, ForeignKeyViolation
from pydantic import AfterValidator, BaseModel, Field

from app.core import Caller, lock, needs, today, update
from app.fields import Free, Qty

router = APIRouter()

See = Annotated[Caller, needs("services.rounds.view")]
Edit = Annotated[Caller, needs("services.rounds.edit")]
Days = Annotated[list[Annotated[int, Field(ge=1, le=7)]], Field(min_length=1, max_length=7),
                 AfterValidator(lambda days: sorted(set(days)))]

# What each standing order o brings on each day of a period, unless a mark says otherwise.
DELIVERED = (
    "FROM standing_orders o CROSS JOIN LATERAL generate_series(greatest(o.starts, {first}), "
    "  least(coalesce(o.ends, {last}), {last}), interval '1 day') x(day) "
    "LEFT JOIN LATERAL (SELECT m.qty FROM standing_marks m WHERE m.order_id = o.id AND m.day = x.day::date "
    "  ORDER BY m.seq DESC LIMIT 1) k ON true "
    "WHERE (k.qty IS NOT NULL OR (extract(isodow FROM x.day)::int = ANY (o.days) "
    "  AND NOT coalesce(x.day::date BETWEEN o.paused_from AND o.paused_until, false)))"
)
BILLED = "(SELECT b.until FROM standing_bills b WHERE b.party_id = {party} ORDER BY b.seq DESC LIMIT 1)"


class NewStanding(BaseModel):
    id: UUID
    party_id: UUID
    item_id: UUID
    qty: Qty
    days: Days = [1, 2, 3, 4, 5, 6, 7]
    starts: date


class StandingEdit(BaseModel):
    ends: date | None = None
    paused_from: date | None = None
    paused_until: date | None = None


@router.get("/api/rounds/orders")
def standing(caller: See):
    return caller.db.execute(
        "SELECT o.id, o.party_id, p.name AS customer, p.phone, p.address, o.item_id, i.name AS item, i.unit, i.price, "
        "  o.qty, o.days, o.starts, o.ends, o.paused_from, o.paused_until FROM standing_orders o "
        "JOIN parties p ON p.id = o.party_id JOIN items i ON i.id = o.item_id "
        "WHERE o.ends IS NULL OR o.ends >= %s ORDER BY p.name, i.name", (today(),)
    ).fetchall()


@router.post("/api/rounds/orders", status_code=204)
def add_standing(body: NewStanding, caller: Edit):
    values = body.model_dump() | {"business_id": caller.business_id, "user_id": caller.user_id}
    try:
        caller.db.execute(
            f"INSERT INTO standing_orders ({', '.join(values)}) VALUES ({', '.join(['%s'] * len(values))}) "
            "ON CONFLICT (id) DO NOTHING", list(values.values()),
        )
    except ForeignKeyViolation:
        raise HTTPException(404, "No such customer or item") from None


@router.patch("/api/rounds/orders/{order_id}", status_code=204)
def edit_standing(order_id: UUID, body: StandingEdit, caller: Edit):
    try:
        update(caller, "standing_orders", order_id, body)
    except CheckViolation:
        raise HTTPException(422, "Enter the first and the last day of the pause") from None


@router.get("/api/rounds")
def deliveries(caller: See, day: date | None = None):
    """What goes out on a day, in the order of the addresses."""
    day = day or today()
    return caller.db.execute(
        "SELECT o.id, o.party_id, p.name AS customer, p.phone, p.address, i.name AS item, i.unit, "
        "  o.qty AS agreed, coalesce(z.qty, o.qty) AS qty FROM (SELECT o.id, k.qty "
        + DELIVERED.format(first="%(day)s::date", last="%(day)s::date") + ") z "
        "JOIN standing_orders o ON o.id = z.id JOIN parties p ON p.id = o.party_id JOIN items i ON i.id = o.item_id "
        "ORDER BY p.address, p.name, i.name", {"day": day},
    ).fetchall()


class Mark(BaseModel):
    order_id: UUID
    day: date
    qty: Free  # 0 when nothing was brought


@router.post("/api/rounds/marks", status_code=204)
def mark(body: Mark, caller: Edit):
    order = caller.db.execute(
        "SELECT o.starts, " + BILLED.format(party="o.party_id") + " AS billed FROM standing_orders o WHERE o.id = %s",
        (body.order_id,)).fetchone()
    if not order:
        raise HTTPException(404, "Not found")
    if order["billed"] and body.day <= order["billed"]:
        raise HTTPException(409, f"The days up to {order['billed']:%d-%m-%Y} are on a bill already")
    if body.day < order["starts"]:
        raise HTTPException(422, "The order had not started on that day")
    caller.db.execute(
        "INSERT INTO standing_marks (business_id, order_id, day, qty, user_id) VALUES (%s, %s, %s, %s, %s)",
        (caller.business_id, body.order_id, body.day, body.qty, caller.user_id),
    )


@router.get("/api/rounds/to-bill")
def to_bill(until: date, caller: See):
    """What each customer got since the last bill."""
    if until > today():
        raise HTTPException(422, "Choose a day up to today")
    rows = caller.db.execute(
        "SELECT z.party_id, p.name AS customer, p.phone, z.item_id, i.name AS item, i.unit, i.price, "
        "  sum(z.qty)::bigint AS qty, count(*) AS days, min(z.day) AS since FROM ("
        "  SELECT o.party_id, o.item_id, x.day::date AS day, coalesce(k.qty, o.qty) AS qty "
        + DELIVERED.format(
            first="coalesce(" + BILLED.format(party="o.party_id") + " + 1, o.starts)", last="%(until)s::date")
        + ") z JOIN parties p ON p.id = z.party_id JOIN items i ON i.id = z.item_id WHERE z.qty > 0 "
        "GROUP BY z.party_id, p.name, p.phone, z.item_id, i.name, i.unit, i.price ORDER BY p.name, i.name",
        {"until": until},
    ).fetchall()
    found: dict[UUID, dict] = {}
    for row in rows:
        one = found.setdefault(row["party_id"], {
            "party_id": row["party_id"], "customer": row["customer"], "phone": row["phone"], "since": row["since"],
            "lines": []})
        one["since"] = min(one["since"], row["since"])
        one["lines"].append({key: row[key] for key in ("item_id", "item", "unit", "price", "qty", "days")})
    return list(found.values())


class Billed(BaseModel):
    party_id: UUID
    until: date


@router.post("/api/rounds/billed", status_code=204)
def billed(body: Billed, caller: Edit):
    """The days up to this one are on a bill now."""
    lock(caller, body.party_id)
    if body.until > today():
        raise HTTPException(422, "Choose a day up to today")
    last = last_bills(caller, body.party_id)
    if last and last[0]["until"] and last[0]["until"] >= body.until:
        raise HTTPException(409, "These days are on a bill already")
    add_bill(caller, body.party_id, body.until)


@router.post("/api/rounds/billed/{party_id}/undo", status_code=204)
def undo(party_id: UUID, caller: Edit):
    """For a bill that was not saved after all."""
    lock(caller, party_id)
    last = last_bills(caller, party_id)
    if not last or not last[0]["until"]:
        raise HTTPException(404, "There is nothing to undo")
    earlier = [one["until"] for one in last[1:] if one["until"] and one["until"] < last[0]["until"]]
    add_bill(caller, party_id, max(earlier, default=None))


def last_bills(caller: Caller, party_id: UUID) -> list[dict]:
    return caller.db.execute(
        "SELECT until FROM standing_bills WHERE party_id = %s ORDER BY seq DESC", (party_id,)).fetchall()


def add_bill(caller: Caller, party_id: UUID, until: date | None) -> None:
    try:
        caller.db.execute(
            "INSERT INTO standing_bills (business_id, party_id, until, user_id) VALUES (%s, %s, %s, %s)",
            (caller.business_id, party_id, until, caller.user_id),
        )
    except ForeignKeyViolation:
        raise HTTPException(404, "No such customer") from None
