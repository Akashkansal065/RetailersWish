"""Things that somebody has to keep an eye on: claims to suppliers, sales
targets, and crates that customers still have."""

from datetime import date, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from psycopg.errors import ForeignKeyViolation, UniqueViolation
from pydantic import BaseModel, Field

from app.core import Caller, lock, needs
from app.fields import MAX_AMOUNT, Name, Note
from app.salespeople import commissions

router = APIRouter()


# ---- Claims ----


@router.get("/api/claims")
def claims(caller: Annotated[Caller, needs("purchases.bills.view")], state: Literal["waiting", "all"] = "waiting"):
    """Goods sent back. The dues went down at once, and here the shop notes whether the
    supplier agreed."""
    return caller.db.execute(
        "SELECT d.id, d.number, d.at, d.party_name AS supplier, d.total, d.note, o.number AS purchase, "
        "  o.id AS purchase_id, o.supplier_ref, coalesce(x.state, 'waiting') AS state, x.note AS answer, "
        "  EXISTS (SELECT FROM document_lines l JOIN stock_moves m ON m.document_id = d.id AND m.item_id = l.item_id "
        "    JOIN batches b ON b.id = m.batch_id WHERE l.document_id = d.id "
        "    AND b.expires < (d.at AT TIME ZONE 'Asia/Kolkata')::date + 90) AS expiry "
        "FROM documents d JOIN documents o ON o.id = d.original_id "
        "LEFT JOIN LATERAL (SELECT state, note FROM claim_steps c WHERE c.document_id = d.id ORDER BY seq DESC LIMIT 1) x "
        "  ON true WHERE d.kind = 'purchase_return' AND (%s OR coalesce(x.state, 'waiting') = 'waiting') "
        "ORDER BY d.at LIMIT 1000", (state == "all",),
    ).fetchall()


class ClaimStep(BaseModel):
    state: Literal["waiting", "accepted", "refused"]
    note: Note = ""


@router.post("/api/claims/{document_id}", status_code=204)
def answer(document_id: UUID, body: ClaimStep, caller: Annotated[Caller, needs("purchases.bills.edit")]):
    if not caller.db.execute(
        "SELECT 1 FROM documents WHERE id = %s AND kind = 'purchase_return'", (document_id,)
    ).fetchone():
        raise HTTPException(404, "Not found")
    caller.db.execute(
        "INSERT INTO claim_steps (business_id, document_id, state, note, user_id) VALUES (%s, %s, %s, %s, %s)",
        (caller.business_id, document_id, body.state, body.note, caller.user_id),
    )


# ---- Sales targets ----


@router.get("/api/targets")
def targets(month: date, caller: Annotated[Caller, needs("reports.commission.view")]):
    first = month.replace(day=1)
    last = (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    sold = {row["id"]: row for row in commissions(caller, first, last)}
    rows = caller.db.execute(
        "SELECT s.id, s.name, t.amount AS target FROM salespeople s LEFT JOIN sales_targets t "
        "  ON t.salesperson_id = s.id AND t.month = %s WHERE s.active OR t.amount IS NOT NULL ORDER BY s.name", (first,),
    ).fetchall()
    return [row | {"sold": sold[row["id"]]["taxable"] if row["id"] in sold else 0} for row in rows]


class Target(BaseModel):
    salesperson_id: UUID
    month: date
    amount: Annotated[int, Field(ge=0, le=MAX_AMOUNT)]


@router.post("/api/targets", status_code=204)
def set_target(body: Target, caller: Annotated[Caller, needs("staff.salespeople.edit")]):
    try:
        caller.db.execute(
            "INSERT INTO sales_targets (business_id, salesperson_id, month, amount) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (business_id, salesperson_id, month) DO UPDATE SET amount = excluded.amount",
            (caller.business_id, body.salesperson_id, body.month.replace(day=1), body.amount),
        )
    except ForeignKeyViolation:
        raise HTTPException(404, "No such salesperson") from None


# ---- Crates ----


class CrateKind(BaseModel):
    id: UUID
    name: Name


class CrateMove(BaseModel):
    id: UUID
    party_id: UUID
    kind_id: UUID
    count: Annotated[int, Field(ge=-100_000, le=100_000)]  # positive went to the customer
    note: Note = ""


SeeCrates = Annotated[Caller, needs("field.crates.view")]
EditCrates = Annotated[Caller, needs("field.crates.edit")]


@router.get("/api/crates")
def crates(caller: SeeCrates):
    """Who still has how many, and the last movements."""
    return {
        "kinds": caller.db.execute("SELECT id, name FROM crate_kinds WHERE active ORDER BY name").fetchall(),
        "held": caller.db.execute(
            "SELECT p.id AS party_id, p.name AS customer, p.phone, k.id AS kind_id, k.name AS kind, sum(m.count)::int AS count, "
            "  max(m.at) FILTER (WHERE m.count < 0) AS last_back FROM crate_moves m JOIN parties p ON p.id = m.party_id "
            "JOIN crate_kinds k ON k.id = m.kind_id GROUP BY p.id, k.id HAVING sum(m.count) <> 0 ORDER BY 6 DESC"
        ).fetchall(),
        "moves": caller.db.execute(
            "SELECT m.id, m.at, p.name AS customer, k.name AS kind, m.count, m.note, u.name AS by FROM crate_moves m "
            "JOIN parties p ON p.id = m.party_id JOIN crate_kinds k ON k.id = m.kind_id JOIN users u ON u.id = m.user_id "
            "ORDER BY m.at DESC LIMIT 200"
        ).fetchall(),
    }


@router.post("/api/crates/kinds", status_code=204)
def add_kind(body: CrateKind, caller: EditCrates):
    try:
        caller.db.execute(
            "INSERT INTO crate_kinds (id, business_id, name) VALUES (%s, %s, %s) ON CONFLICT (id) DO NOTHING",
            (body.id, caller.business_id, body.name))
    except UniqueViolation:
        raise HTTPException(409, "There is already a kind with this name") from None


@router.post("/api/crates", status_code=204)
def move(body: CrateMove, caller: EditCrates):
    if not body.count:
        raise HTTPException(422, "Enter how many")
    lock(caller, body.id)
    try:
        caller.db.execute(
            "INSERT INTO crate_moves (id, business_id, party_id, kind_id, count, note, user_id) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
            (body.id, caller.business_id, body.party_id, body.kind_id, body.count, body.note, caller.user_id))
    except ForeignKeyViolation:
        raise HTTPException(404, "No such customer or kind") from None
