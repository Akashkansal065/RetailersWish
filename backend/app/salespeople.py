"""People who sell on the shop floor, and the commission they earn.

They need no sign-in: the cashier chooses who helped the customer.
"""

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException
from psycopg.errors import ForeignKeyViolation, UniqueViolation
from pydantic import BaseModel, Field

from app.core import Caller, lock, needs, update
from app.fields import Name, Phone
from app.reports import SALES, SIGN, dates

router = APIRouter()

Edit = Annotated[Caller, needs("staff.salespeople.edit")]
Commission = Annotated[int, Field(ge=0, le=10000)]


class NewSalesperson(BaseModel):
    id: UUID
    name: Name
    phone: Phone = ""
    commission_bp: Commission = 0
    user_id: UUID | None = None  # their own sign-in, for taking orders on a beat


class SalespersonEdit(BaseModel):
    name: Name = None
    phone: Phone = None
    commission_bp: Commission = None
    user_id: UUID | None = None
    active: bool = None


@router.get("/api/salespeople")
def salespeople(caller: Annotated[Caller, needs("staff.salespeople.view")]):
    return caller.db.execute(
        "SELECT id, name, phone, commission_bp, user_id, active FROM salespeople ORDER BY name"
    ).fetchall()


@router.post("/api/salespeople", status_code=204)
def add_salesperson(body: NewSalesperson, caller: Edit):
    lock(caller, body.id)
    if caller.db.execute("SELECT 1 FROM salespeople WHERE id = %s", (body.id,)).fetchone():
        return
    try:
        caller.db.execute(
            "INSERT INTO salespeople (id, business_id, name, phone, commission_bp, user_id) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (body.id, caller.business_id, body.name, body.phone, body.commission_bp, body.user_id),
        )
    except UniqueViolation:
        raise HTTPException(409, "Someone with this name or sign-in is already listed") from None
    except ForeignKeyViolation:
        raise HTTPException(404, "No such sign-in") from None


@router.patch("/api/salespeople/{person_id}", status_code=204)
def edit_salesperson(person_id: UUID, body: SalespersonEdit, caller: Edit):
    try:
        update(caller, "salespeople", person_id, body)
    except UniqueViolation:
        raise HTTPException(409, "Someone with this name or sign-in is already listed") from None
    except ForeignKeyViolation:
        raise HTTPException(404, "No such sign-in") from None


@router.get("/api/reports/salespeople")
def commission(
    start: date, end: date, caller: Annotated[Caller, needs("reports.commission.view")]
):
    return commissions(caller, start, end)


def commissions(caller: Caller, start: date, end: date) -> list[dict]:
    """Sales before tax by salesperson, less returns of what they sold, and the commission."""
    rows = caller.db.execute(
        "SELECT p.id, p.name, p.commission_bp, count(*) FILTER (WHERE d.kind = 'sale') AS bills, "
        f"  sum({SIGN} * d.total)::bigint AS total, sum({SIGN} * d.taxable)::bigint AS taxable, "
        # At the rate of the day of the bill, without items that give no commission.
        f"  round(sum({SIGN} * coalesce(o.commission_bp, d.commission_bp, p.commission_bp) / 10000.0 * CASE WHEN x.without IS NULL "
        "    THEN d.taxable ELSE d.taxable - x.without END))::bigint AS commission "
        "FROM documents d LEFT JOIN documents o ON o.id = d.original_id "
        "LEFT JOIN LATERAL (SELECT sum(l.taxable) AS without FROM document_lines l JOIN items i ON i.id = l.item_id "
        "  WHERE l.document_id = d.id AND i.no_commission) x ON true "
        "LEFT JOIN salespeople p ON p.id = coalesce(d.salesperson_id, o.salesperson_id) "
        f"WHERE {SALES} GROUP BY p.id ORDER BY total DESC", dates(start, end),
    ).fetchall()
    for row in rows:
        row["commission"] = row["commission"] or 0
    return rows
