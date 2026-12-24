"""Store credit and gift vouchers: money the shop owes to whoever holds the code.

Selling a gift voucher is not a sale of goods, so no GST is charged on it. The tax
comes on the bill that it pays for.
"""

from datetime import datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core import IST, Caller, lock, needs, one_store, today
from app.fields import MAX_AMOUNT
from app.money import Payment, record, reverse_money

router = APIRouter()

Code = Annotated[str, Field(pattern=r"^[0-9]{12}$")]
Edit = Annotated[Caller, needs("billing.vouchers.edit")]


class Credit(BaseModel):
    """Part of a bill that is paid with a voucher."""

    code: Code
    amount: Annotated[int, Field(gt=0, le=MAX_AMOUNT)]


def find(caller: Caller, code: str) -> dict | None:
    return caller.db.execute(
        "SELECT v.id, v.code, v.kind, v.party_name, v.expires, v.at, "
        "       coalesce(sum(e.amount), 0)::bigint AS balance "
        "FROM vouchers v LEFT JOIN voucher_entries e ON e.voucher_id = v.id "
        "WHERE v.code = %s GROUP BY v.id", (code,),
    ).fetchone()


def enter(caller: Caller, voucher_id: UUID, amount: int, kind: str, **more) -> None:
    values = {
        "business_id": caller.business_id, "user_id": caller.user_id, "voucher_id": voucher_id,
        "amount": amount, "kind": kind, **more,
    }
    caller.db.execute(
        f"INSERT INTO voucher_entries ({', '.join(values)}) "
        f"VALUES ({', '.join(['%s'] * len(values))})", list(values.values()),
    )


def issue(caller: Caller, credit: Credit, kind: str, party_name: str = "", document_id=None) -> UUID:
    days = caller.db.execute("SELECT credit_days AS n FROM businesses").fetchone()["n"]
    if find(caller, credit.code):
        raise HTTPException(409, "This voucher code is already used. Try again.")
    voucher = caller.db.execute(
        "INSERT INTO vouchers (business_id, code, kind, party_name, expires, user_id) "
        "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
        (caller.business_id, credit.code, kind, party_name,
         today() + timedelta(days=days) if days else None, caller.user_id),
    ).fetchone()["id"]
    enter(caller, voucher, credit.amount, "issued", document_id=document_id)
    return voucher


def problem_with(caller: Caller, credit: Credit, at: datetime) -> str | None:
    """What the owner should look at. The bill is already printed, so it is saved anyway."""
    lock(caller, f"voucher:{credit.code}")
    voucher = find(caller, credit.code)
    if not voucher:
        return f"Store credit {credit.code} does not exist"
    if credit.amount > voucher["balance"]:
        return f"Store credit {credit.code} was already used"
    if voucher["expires"] and voucher["expires"] < at.astimezone(IST).date():
        return f"Store credit {credit.code} had expired"
    return None


def spend(caller: Caller, credit: Credit, bill) -> None:
    if voucher := find(caller, credit.code):
        enter(caller, voucher["id"], -credit.amount, "used",
              document_id=bill.id, at=bill.at, user_id=bill.user_id)


@router.get("/api/vouchers")
def vouchers(caller: Annotated[Caller, needs("billing.vouchers.view")], used_up: bool = False):
    return caller.db.execute(
        "SELECT v.id, v.code, v.kind, v.party_name, v.expires, v.at, u.name AS by, "
        "       sum(e.amount) FILTER (WHERE e.kind = 'issued')::bigint AS amount, "
        "       sum(e.amount)::bigint AS balance, "
        "       bool_or(e.kind = 'cancelled') AS cancelled, max(d.number) FILTER "
        "         (WHERE e.kind = 'issued') AS number "
        "FROM vouchers v JOIN voucher_entries e ON e.voucher_id = v.id "
        "JOIN users u ON u.id = v.user_id LEFT JOIN documents d ON d.id = e.document_id "
        "GROUP BY v.id, u.name HAVING %s OR sum(e.amount) <> 0 ORDER BY v.at DESC LIMIT 2000",
        (used_up,),
    ).fetchall()


@router.get("/api/vouchers/{code}")
def voucher(
    code: Code, caller: Annotated[Caller, needs("billing.counter.edit", "billing.vouchers.view")]
):
    """What is left, for the counter to take off a bill."""
    found = find(caller, code)
    if not found:
        raise HTTPException(404, "No such store credit or gift voucher")
    if found["expires"] and found["expires"] < today():
        raise HTTPException(409, f"This expired on {found['expires']:%d-%m-%Y}")
    if found["balance"] <= 0:
        raise HTTPException(409, "This has already been used in full")
    return found


class NewVoucher(BaseModel):
    id: UUID
    code: Code
    party_name: Annotated[str, Field(max_length=120)] = ""
    payment: Payment


@router.post("/api/vouchers", status_code=201)
def sell_voucher(body: NewVoucher, caller: Edit):
    lock(caller, body.id)
    old = caller.db.execute(
        "SELECT 1 FROM money_entries WHERE id = %s AND kind = 'voucher'", (body.id,)
    ).fetchone()
    if not old:
        credit = Credit(code=body.code, amount=body.payment.amount)
        voucher = issue(caller, credit, "gift", body.party_name.strip())
        record(caller, one_store(caller), body.payment.method, body.payment.amount, "voucher",
               id=body.id, voucher_id=voucher, note=f"Gift voucher {body.code}")
    return find(caller, body.code)


@router.post("/api/vouchers/{code}/cancel", status_code=204)
def cancel_voucher(code: Code, caller: Edit):
    """Take back a gift voucher that nobody has used, and return the money."""
    lock(caller, f"voucher:{code}")
    found = find(caller, code)
    if not found or found["kind"] != "gift":
        raise HTTPException(404, "No such gift voucher")
    if caller.db.execute(
        "SELECT 1 FROM voucher_entries WHERE voucher_id = %s AND kind <> 'issued'", (found["id"],)
    ).fetchone():
        raise HTTPException(409, "This voucher was already used or cancelled")
    money = caller.db.execute(
        "SELECT * FROM money_entries WHERE voucher_id = %s AND kind = 'voucher'", (found["id"],)
    ).fetchone()
    if not money:
        raise HTTPException(409, "This voucher was sold at another store")
    enter(caller, found["id"], -found["balance"], "cancelled")
    reverse_money(caller, money)
