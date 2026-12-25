"""Member levels, and keeping in touch with customers who agreed to it.

What a level gives are ordinary offers that carry the level, so counters work them out
without internet. A paid membership is a service on a bill.
"""

from datetime import date, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from psycopg.errors import ForeignKeyViolation, UniqueViolation
from pydantic import BaseModel, Field

from app.core import IST, Caller, every_store, lock, needs, today, update
from app.fields import MAX_AMOUNT, Name

router = APIRouter()

Months = Annotated[int, Field(ge=0, le=120)]


# Whoever buys for this much in 12 months gets the level by itself.
Spend = Annotated[int, Field(gt=0, le=MAX_AMOUNT)]


class NewLevel(BaseModel):
    id: UUID
    name: Name
    months: Months = 12  # 0 never ends
    item_id: UUID | None = None
    spend: Spend | None = None
    points_percent: Annotated[int, Field(ge=0, le=1000)] = 100  # 200 is two points where others get one


class LevelEdit(BaseModel):
    name: Name = None
    months: Months = None
    item_id: UUID | None = None
    spend: Spend | None = None
    points_percent: Annotated[int, Field(ge=0, le=1000)] = None
    active: bool = None


@router.get("/api/member-levels")
def levels(caller: Annotated[Caller, needs("billing.offers.view", "customers.list.view")]):
    return caller.db.execute(
        "SELECT l.id, l.name, l.months, l.item_id, l.spend, l.points_percent, l.active, i.name AS item, i.price, "
        "  (SELECT count(*) FROM parties p WHERE p.level_id = l.id AND p.active "
        "    AND (p.member_until IS NULL OR p.member_until >= %s)) AS members "
        "FROM member_levels l LEFT JOIN items i ON i.id = l.item_id ORDER BY l.name", (today(),)
    ).fetchall()


def check_item(caller: Caller, item_id: UUID | None) -> None:
    if item_id and not caller.db.execute(
        "SELECT 1 FROM items WHERE id = %s AND is_service", (item_id,)
    ).fetchone():
        raise HTTPException(422, "Choose an item that is a service without stock")


@router.post("/api/member-levels", status_code=204)
def add_level(body: NewLevel, caller: Annotated[Caller, needs("billing.offers.edit")]):
    lock(caller, body.id)
    if caller.db.execute("SELECT 1 FROM member_levels WHERE id = %s", (body.id,)).fetchone():
        return
    check_item(caller, body.item_id)
    try:
        caller.db.execute(
            "INSERT INTO member_levels (id, business_id, name, months, item_id, spend, points_percent) VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (body.id, caller.business_id, body.name, body.months, body.item_id, body.spend, body.points_percent),
        )
    except UniqueViolation:
        raise HTTPException(409, "There is already a level with this name") from None


@router.patch("/api/member-levels/{level_id}", status_code=204)
def edit_level(level_id: UUID, body: LevelEdit, caller: Annotated[Caller, needs("billing.offers.edit")]):
    check_item(caller, body.item_id)
    try:
        update(caller, "member_levels", level_id, body)
    except UniqueViolation:
        raise HTTPException(409, "There is already a level with this name") from None
    except ForeignKeyViolation:
        raise HTTPException(404, "No such item") from None


def months_after(day: date, months: int) -> date:
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    first = date(year, month + 1, 1)
    last = (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    return min(first + timedelta(days=day.day - 1), last)


def join(caller: Caller, party_id: UUID | None, lines: list, at: datetime) -> None:
    """A bill with the service of a level on it makes the customer a member, or for longer."""
    if not party_id:
        return
    bought = {line.item_id: line.qty // 1000 for line in lines if line.qty >= 1000}
    level = caller.db.execute(
        "SELECT id, months, item_id FROM member_levels WHERE active AND item_id = ANY(%s) ORDER BY months DESC LIMIT 1",
        (list(bought),),
    ).fetchone()
    if not level:
        return
    now = caller.db.execute(
        "SELECT level_id, member_until FROM parties WHERE id = %s FOR UPDATE", (party_id,)).fetchone()
    start = at.astimezone(IST).date()
    if now["level_id"] == level["id"] and now["member_until"]:
        start = max(start, now["member_until"])
    until = months_after(start, level["months"] * bought[level["item_id"]]) if level["months"] else None
    caller.db.execute(
        "UPDATE parties SET level_id = %s, member_until = %s WHERE id = %s", (level["id"], until, party_id))


def leave(caller: Caller, party_id: UUID | None, lines: list, at: datetime) -> None:
    """A membership that is given back ends, or gets shorter by what was paid for."""
    back = {line.item_id: line.qty // 1000 for line in lines if line.qty >= 1000}
    found = party_id and caller.db.execute(
        "SELECT p.member_until, l.months, l.item_id FROM parties p JOIN member_levels l ON l.id = p.level_id "
        "WHERE p.id = %s AND l.item_id = ANY(%s) FOR UPDATE OF p", (party_id, list(back))).fetchone()
    if not found:
        return
    until = found["member_until"] and months_after(found["member_until"], -found["months"] * back[found["item_id"]])
    gone = not until or until <= at.astimezone(IST).date()
    caller.db.execute("UPDATE parties SET level_id = CASE WHEN %s THEN NULL ELSE level_id END, member_until = %s WHERE id = %s",
                      (gone, None if gone else until, party_id))


def raise_levels(caller: Caller) -> int:
    """Gives the best level that a customer's shopping has reached, and renews it in its last month.
    A level that was paid for or set by hand is never taken away."""
    return caller.db.execute(
        "UPDATE parties p SET level_id = n.level_id, member_until = CASE WHEN n.months > 0 THEN "
        "    (%(day)s + make_interval(months => n.months))::date END "
        "FROM (SELECT DISTINCT ON (d.party_id) d.party_id, l.id AS level_id, l.months, l.spend FROM ("
        "    SELECT party_id, sum(CASE WHEN kind IN ('sale', 'sale_debit') THEN total ELSE -total END) AS spent FROM documents "
        "    WHERE party_id IS NOT NULL AND kind IN ('sale', 'sale_debit', 'sale_return', 'sale_credit') "
        "      AND at > now() - interval '12 months' GROUP BY party_id) d "
        "  JOIN member_levels l ON l.active AND l.spend <= d.spent ORDER BY d.party_id, l.spend DESC) n "
        "WHERE p.id = n.party_id AND p.active AND p.kind = 'customer' AND ("
        "  p.level_id IS NULL OR p.member_until < %(day)s OR (p.level_id = n.level_id AND p.member_until <= %(day)s + 30 AND n.months > 1) "
        "  OR EXISTS (SELECT FROM member_levels o WHERE o.id = p.level_id AND o.spend < n.spend))", {"day": today()}).rowcount


# ---- Birthdays, and customers who stay away ----


AGREED = "(SELECT c.given FROM consents c WHERE c.party_id = p.id ORDER BY c.seq DESC LIMIT 1)"


@router.get("/api/keep-in-touch")
def keep_in_touch(
    caller: Annotated[Caller, needs("customers.touch.view")], days: Annotated[int, Query(ge=15, le=365)] = 60,
):
    """Only customers who agreed to get offers, and whom nobody has written to yet."""
    soon = [today() + timedelta(days=more) for more in range(7)]
    marks = [f"{day:%m-%d}" for day in soon]
    if "02-28" in marks and not any(day.month == 2 and day.day == 29 for day in soon):
        marks.append("02-29")  # In most years these people have no birthday of their own.
    with every_store(caller):
        birthdays = caller.db.execute(
            "SELECT p.id, p.name, p.phone, p.birthday FROM parties p WHERE p.kind = 'customer' AND p.active "
            f"AND p.phone <> '' AND p.birthday = ANY(%s) AND {AGREED} AND NOT EXISTS (SELECT FROM customer_contacts x "
            "  WHERE x.party_id = p.id AND x.kind = 'birthday' AND x.at > now() - interval '300 days') "
            "ORDER BY array_position(%s, p.birthday), p.name", (marks, marks),
        ).fetchall()
        away = caller.db.execute(
            "SELECT p.id, p.name, p.phone, d.last, d.bills, d.total FROM parties p "
            "JOIN LATERAL (SELECT max(at) AS last, count(*) AS bills, sum(total)::bigint AS total FROM documents "
            "  WHERE party_id = p.id AND kind = 'sale') d ON true "
            f"WHERE p.kind = 'customer' AND p.active AND p.phone <> '' AND {AGREED} "
            "AND d.last < now() - make_interval(days => %(days)s) AND d.last > now() - interval '2 years' "
            "AND NOT EXISTS (SELECT FROM customer_contacts x WHERE x.party_id = p.id AND x.kind = 'away' "
            "  AND x.at > greatest(d.last, now() - interval '90 days')) "
            "ORDER BY d.total DESC LIMIT 300", {"days": days},
        ).fetchall()
    return {"birthdays": birthdays, "away": away}


class Contact(BaseModel):
    kind: Literal["birthday", "away"]


@router.post("/api/keep-in-touch/{party_id}", status_code=204)
def written_to(party_id: UUID, body: Contact, caller: Annotated[Caller, needs("customers.touch.edit")]):
    try:
        caller.db.execute(
            "INSERT INTO customer_contacts (business_id, party_id, kind, user_id) VALUES (%s, %s, %s, %s)",
            (caller.business_id, party_id, body.kind, caller.user_id),
        )
    except ForeignKeyViolation:
        raise HTTPException(404, "No such customer") from None
