"""Payments by customers through the shop's own Razorpay account, with proof that they came.

The customer pays on Razorpay's page. We ask Razorpay whether the money is there, and never
believe a screenshot or an address bar."""

import os
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request
from psycopg import Connection
from pydantic import BaseModel, Field

from app import razorpay, vault
from app.core import Caller, lock, needs
from app.fields import MAX_AMOUNT

router = APIRouter()


def keys(db: Connection, business: UUID) -> list[str] | None:
    return vault.load_shop(db, business, "razorpay.key_id", "razorpay.key_secret")


def home(request: Request) -> str:
    return (os.environ.get("PUBLIC_URL") or str(request.base_url)).rstrip("/")


def ask_for(
    db: Connection, business: UUID, held: list[str], kind: str, amount: int, text: str,
    back_to: str | None = None, order: UUID | None = None, id: UUID | None = None,
) -> str:
    """Start a payment, and give the address where the customer pays."""
    id = id or uuid4()
    try:
        link = razorpay.start(held, id, amount, text, back_to)
    except razorpay.RazorpayProblem as problem:
        raise HTTPException(424, f"Razorpay could not start the payment: {problem}") from None
    db.execute(
        "INSERT INTO payment_requests (id, business_id, kind, order_id, amount, link_id, link) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s)", (id, business, kind, order, amount, link["id"], link["short_url"]))
    return link["short_url"]


def came(db: Connection, held: list[str] | None, row: dict) -> bool:
    if row["paid_at"]:
        return True
    if not held:
        return False
    try:
        link = razorpay.call(held, "GET", f"payment_links/{row['link_id']}")
    except razorpay.RazorpayProblem:
        return False  # Asked again in a moment.
    if link["status"] != "paid" or link["amount_paid"] < row["amount"]:
        return False
    payment = next((one["payment_id"] for one in link.get("payments") or []), "")
    db.execute("UPDATE payment_requests SET paid_at = now(), payment_id = %s WHERE id = %s", (payment, row["id"]))
    return True


class Ask(BaseModel):
    id: UUID
    amount: Annotated[int, Field(ge=100, le=MAX_AMOUNT)]


@router.post("/api/payment-requests")
def ask(body: Ask, caller: Annotated[Caller, needs("billing.counter.edit")]):
    lock(caller, body.id)
    old = caller.db.execute("SELECT amount, link FROM payment_requests WHERE id = %s", (body.id,)).fetchone()
    if old:
        if old["amount"] != body.amount:
            raise HTTPException(409, "Something different was already saved with this ID")
        return {"link": old["link"]}
    held = keys(caller.db, caller.business_id)
    if not held:
        raise HTTPException(409, "First enter the shop's Razorpay keys under Business, Connections")
    shop = caller.db.execute("SELECT name FROM businesses").fetchone()["name"]
    return {"link": ask_for(caller.db, caller.business_id, held, "counter", body.amount, f"Bill at {shop}", id=body.id)}


@router.get("/api/payment-requests/{request_id}")
def look(request_id: UUID, caller: Annotated[Caller, needs("billing.counter.edit")]):
    row = caller.db.execute("SELECT * FROM payment_requests WHERE id = %s FOR UPDATE", (request_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Not found")
    return {"paid": came(caller.db, keys(caller.db, caller.business_id), row)}
