"""Plans, and what the shops paid."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from psycopg.errors import ForeignKeyViolation, UniqueViolation
from pydantic import AfterValidator, BaseModel, Field, StringConstraints

from app import billing, razorpay
from app.core import between
from app.fields import Name, Note
from app.panel.core import Member, needs
from app.permissions import CATALOGUE, IN_EVERY_PLAN

router = APIRouter()

SeePlans = Annotated[Member, needs("money.plans.view")]
EditPlans = Annotated[Member, needs("money.plans.edit")]
SeePayments = Annotated[Member, needs("money.payments.view")]
EditPayments = Annotated[Member, needs("money.payments.edit")]

TABS = {f"{feature}.{tab}" for feature, entry in CATALOGUE.items() for tab in entry["tabs"]}


def can_be_left_out(tabs: list[str]) -> list[str]:
    if wrong := set(tabs) - (TABS - IN_EVERY_PLAN):
        raise ValueError(f"every plan has these tabs: {', '.join(sorted(wrong))}")
    return sorted(set(tabs))


@router.get("/api/plans")
def plans(member: SeePlans):
    return {
        "plans": member.db.execute(
            "SELECT p.*, (SELECT count(*) FROM subscriptions s WHERE s.plan_id = p.id AND s.state <> 'closed') AS shops "
            "FROM plans p ORDER BY position, price_month, name").fetchall(),
        "tabs": [
            {"feature": entry["label"], "tabs": [
                {"code": f"{feature}.{tab}", "label": details["label"], "fixed": f"{feature}.{tab}" in IN_EVERY_PLAN}
                for tab, details in entry["tabs"].items()]}
            for feature, entry in CATALOGUE.items()
        ],
    }


Price = Annotated[int, Field(ge=100, le=100_000_000)] | None  # up to 10 lakh rupees
Most = Annotated[int, Field(ge=1, le=100_000)] | None


class Plan(BaseModel):
    name: Name
    about: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] = ""
    price_month: Price = None
    price_year: Price = None
    max_users: Most = None
    max_stores: Most = None
    left_out: Annotated[list[str], AfterValidator(can_be_left_out)] = []
    on_sale: bool = True
    position: Annotated[int, Field(ge=0, le=1000)] = 0


COLUMNS = list(Plan.model_fields)


@router.post("/api/plans", status_code=201)
def add_plan(body: Plan, member: EditPlans):
    values = body.model_dump()
    try:
        added = member.db.execute(
            f"INSERT INTO plans ({', '.join(COLUMNS)}) VALUES ({', '.join(f'%({one})s' for one in COLUMNS)}) "
            "RETURNING id", values).fetchone()
    except UniqueViolation:
        raise HTTPException(409, "Another plan has this name") from None
    member.log("Added a plan", **values)
    return added


@router.put("/api/plans/{plan}", status_code=204)
def edit_plan(plan: UUID, body: Plan, member: EditPlans):
    old, values = billing.find_plan(member.db, plan), body.model_dump()
    if not old:
        raise HTTPException(404, "No such plan")
    try:
        member.db.execute(
            f"UPDATE plans SET {', '.join(f'{one} = %({one})s' for one in COLUMNS)} WHERE id = %(id)s",
            {**values, "id": plan})
    except UniqueViolation:
        raise HTTPException(409, "Another plan has this name") from None
    member.log(f"Changed the plan {old['name']}", **{
        key: [old[key], value] for key, value in values.items() if old[key] != value})


@router.delete("/api/plans/{plan}", status_code=204)
def delete_plan(plan: UUID, member: EditPlans):
    old = billing.find_plan(member.db, plan)
    if not old:
        raise HTTPException(404, "No such plan")
    try:
        member.db.execute("DELETE FROM plans WHERE id = %s", (plan,))
    except ForeignKeyViolation:
        raise HTTPException(409, "Shops have, or paid for, this plan. Take it off sale instead.") from None
    member.log("Deleted a plan", name=old["name"])


# ---- Payments ----


PAYMENTS = (
    "SELECT p.id, p.at, p.paid_at, p.months, p.amount, p.method, p.state, p.number, p.reference, p.ends_on, p.invoice, "
    "  n.name AS plan, b.name AS shop, b.id AS shop_id FROM plan_payments p JOIN plans n ON n.id = p.plan_id "
    "JOIN businesses b ON b.id = p.business_id "
)


@router.get("/api/payments")
def payments(start: date, end: date, member: SeePayments):
    return member.db.execute(
        f"{PAYMENTS} WHERE coalesce(p.paid_at, p.at) >= %s AND coalesce(p.paid_at, p.at) < %s "
        "ORDER BY coalesce(p.paid_at, p.at) DESC", between(start, end)).fetchall()


@router.get("/api/shops/{shop}/payments")
def shop_payments(shop: UUID, member: SeePayments):
    return member.db.execute(f"{PAYMENTS} WHERE p.business_id = %s ORDER BY p.at DESC LIMIT 200", (shop,)).fetchall()


class NewPayment(BaseModel):
    id: UUID  # made by the screen, so that sending it twice records it once
    plan_id: UUID
    months: Annotated[int, Field(ge=1, le=60)]
    amount: Annotated[int, Field(ge=100, le=1_000_000_000)]
    method: Literal["upi", "bank", "cash", "card", "other"]
    reference: Note = ""


@router.post("/api/shops/{shop}/payments", status_code=201)
def record_payment(shop: UUID, body: NewPayment, member: EditPayments):
    """Money that came some other way than through Razorpay."""
    db = member.db
    held = db.execute("SELECT ends_on FROM subscriptions WHERE business_id = %s FOR UPDATE", (shop,)).fetchone()
    if not held or not billing.find_plan(db, body.plan_id):
        raise HTTPException(404, "No such shop or plan")
    if db.execute("SELECT 1 FROM plan_payments WHERE id = %s", (body.id,)).fetchone():
        raise HTTPException(409, "This payment is already saved")
    billing.add_payment(db, {**body.model_dump(), "business_id": shop})
    paid = billing.settle(db, body.id, body.reference)
    member.log("Recorded a payment", shop, number=paid["number"], amount=body.amount, months=body.months,
               method=body.method, reference=body.reference)
    return {"number": paid["number"], "ends_on": paid["ends_on"]}


@router.post("/api/payments/{payment}/check")
def check_payment(payment: UUID, member: EditPayments):
    """Ask Razorpay whether a payment that looks unfinished was paid after all."""
    row = member.db.execute(
        "SELECT * FROM plan_payments WHERE id = %s AND link_id IS NOT NULL", (payment,)).fetchone()
    if not row:
        raise HTTPException(404, "No such online payment")
    try:
        paid = billing.check_links(member.db, [row]) if row["state"] != "paid" else 1
    except razorpay.RazorpayProblem as problem:
        raise HTTPException(424, f"Razorpay: {problem}") from None
    member.log("Checked a payment with Razorpay", row["business_id"], paid=bool(paid))
    return {"paid": bool(paid)}
