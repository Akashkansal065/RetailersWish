"""Loyalty points: earned on bills, used as money on later bills.

GST stays on the full price of a bill, because points are treated as a way to pay and
not as a discount.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core import IST, Caller, every_store, lock, needs
from app.documents import TAKEN_OFF
from app.fields import MAX_AMOUNT, Note
from app.taxes import divide

router = APIRouter()


class Points(BaseModel):
    """Points that pay part of a bill."""

    points: Annotated[int, Field(gt=0, le=1_000_000_000)]
    amount: Annotated[int, Field(gt=0, le=MAX_AMOUNT)]


def enter(caller: Caller, party_id: UUID, points: int, kind: str, **more) -> None:
    values = {
        "business_id": caller.business_id, "user_id": caller.user_id, "party_id": party_id,
        "points": points, "kind": kind, **more,
    }
    caller.db.execute(
        f"INSERT INTO point_entries ({', '.join(values)}) "
        f"VALUES ({', '.join(['%s'] * len(values))})", list(values.values()),
    )


def balance(caller: Caller, party_id: UUID) -> int:
    return caller.db.execute(
        "SELECT coalesce(sum(points), 0)::bigint AS n FROM point_entries WHERE party_id = %s",
        (party_id,),
    ).fetchone()["n"]


def points_problem(caller: Caller, bill) -> str:
    """What the owner should look at. The bill is already printed, so it is saved anyway."""
    if not bill.points:
        return ""
    lock(caller, f"points:{bill.party_id}")
    if bill.points.points > balance(caller, bill.party_id):
        return "The customer did not have this many points"
    value = caller.db.execute("SELECT point_value AS n FROM businesses").fetchone()["n"]
    if bill.points.amount > bill.points.points * value:
        return "The value of a point differs from the current settings"
    return ""


def settle_points(caller: Caller, bill) -> None:
    """Take off the points that paid for a bill, and add those that it earned."""
    if not bill.party_id:
        return
    more = {"document_id": bill.id, "at": bill.at, "user_id": bill.user_id}
    paid = 0
    if bill.points:
        paid = bill.points.amount
        enter(caller, bill.party_id, -bill.points.points, "used", amount=paid, **more)
    # The counter works out the same number for the printed bill, see newBill in device.ts.
    rule = caller.db.execute(
        "SELECT b.point_spend AS spend, coalesce((SELECT l.points_percent FROM parties p JOIN member_levels l ON l.id = p.level_id "
        "  WHERE p.id = %s AND (p.member_until IS NULL OR p.member_until >= %s)), 100) AS percent FROM businesses b",
        (bill.party_id, bill.at.astimezone(IST).date())).fetchone()
    if rule["spend"] and (earned := (bill.total - paid) * rule["percent"] // (rule["spend"] * 100)):
        enter(caller, bill.party_id, earned, "earned", **more)


def points_part(caller: Caller, original: dict, total: int) -> tuple[int, int]:
    """How much of a refund goes back as points, and how many: the share of the bill that points
    paid. The last return takes what is left, so it always adds up."""
    with every_store(caller):
        used = caller.db.execute(
            "SELECT coalesce(sum(p.amount) FILTER (WHERE p.document_id = %(id)s), 0)::bigint AS amount, "
            "  coalesce(-sum(p.points) FILTER (WHERE p.document_id = %(id)s), 0)::bigint AS points, "
            "  coalesce(sum(p.amount), 0)::bigint AS amount_left, coalesce(-sum(p.points), 0)::bigint AS points_left "
            "FROM point_entries p JOIN documents d ON d.id = p.document_id "
            "WHERE p.kind = 'used' AND %(id)s IN (d.id, d.original_id)", {"id": original["id"]}).fetchone()
        left = original["total"] - caller.db.execute(
            f"SELECT {TAKEN_OFF} AS n FROM documents d WHERE d.id = %s", (original["id"],)).fetchone()["n"]
    if not used["amount_left"]:
        return 0, 0
    if total >= left:
        return min(used["amount_left"], total), used["points_left"]
    return (min(divide(used["amount"] * total, original["total"]), used["amount_left"]),
            min(divide(used["points"] * total, original["total"]), used["points_left"]))


def take_back_points(caller: Caller, original: dict, document_id: UUID) -> None:
    """After a return or credit note, a customer keeps points only for what they kept."""
    if not original["party_id"] or not original["total"]:
        return
    with every_store(caller):
        row = caller.db.execute(
            "SELECT coalesce(sum(p.points) FILTER (WHERE p.kind = 'earned'), 0)::bigint AS earned, "
            "       coalesce(sum(p.points), 0)::bigint AS left "
            "FROM point_entries p JOIN documents d ON d.id = p.document_id "
            "WHERE p.kind IN ('earned', 'returned') AND %(id)s IN (d.id, d.original_id)",
            {"id": original["id"]},
        ).fetchone()
        gone = caller.db.execute(
            "SELECT greatest(sum(CASE kind WHEN 'sale_debit' THEN -total ELSE total END), 0)::bigint AS n FROM documents "
            "WHERE original_id = %s", (original["id"],),
        ).fetchone()["n"]
    keep = max(0, original["total"] - gone) * row["earned"] // original["total"]
    if row["left"] > keep:
        enter(caller, original["party_id"], keep - row["left"], "returned", document_id=document_id)


def expire_points(caller: Caller) -> int:
    """Points that are older than the shop allows. The oldest are used first, so what was used or
    taken back since comes off them."""
    return caller.db.execute(
        "INSERT INTO point_entries (business_id, party_id, points, kind, user_id) "
        "SELECT %(shop)s, party_id, -old, 'expired', %(user)s FROM (SELECT p.party_id, "
        "    (coalesce(sum(p.points) FILTER (WHERE p.points > 0 AND p.at < now() - make_interval(days => b.point_days)), 0) "
        "     + coalesce(sum(p.points) FILTER (WHERE p.points < 0), 0))::bigint AS old "
        "  FROM point_entries p CROSS JOIN businesses b WHERE b.point_days IS NOT NULL AND b.id = %(shop)s GROUP BY p.party_id) x "
        "WHERE old > 0", {"shop": caller.business_id, "user": caller.user_id}).rowcount


class PointChange(BaseModel):
    points: Annotated[int, Field(ge=-1_000_000_000, le=1_000_000_000)]
    note: Annotated[Note, Field(min_length=1)]
    id: UUID


@router.get("/api/customers/{party_id}/points")
def points(party_id: UUID, caller: Annotated[Caller, needs("customers.list.view")]):
    with every_store(caller):  # Points belong to the customer, not to a store.
        return caller.db.execute(
            "SELECT p.id, p.at, p.points, p.amount, p.kind, p.note, d.number, u.name AS by "
            "FROM point_entries p JOIN users u ON u.id = p.user_id "
            "LEFT JOIN documents d ON d.id = p.document_id "
            "WHERE p.party_id = %s ORDER BY p.at DESC LIMIT 500", (party_id,),
        ).fetchall()


@router.post("/api/customers/{party_id}/points", status_code=204)
def change_points(
    party_id: UUID, body: PointChange, caller: Annotated[Caller, needs("customers.points.edit")]
):
    """Points brought from an old system, a gift, or a correction."""
    lock(caller, f"points:{party_id}")
    if caller.db.execute("SELECT 1 FROM point_entries WHERE id = %s", (body.id,)).fetchone():
        return
    if not caller.db.execute(
        "SELECT 1 FROM parties WHERE id = %s AND kind = 'customer'", (party_id,)
    ).fetchone():
        raise HTTPException(404, "No such customer")
    if not body.points or balance(caller, party_id) + body.points < 0:
        raise HTTPException(422, "The customer does not have that many points")
    enter(caller, party_id, body.points, "correction", id=body.id, note=body.note)
