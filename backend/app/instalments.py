"""Dues that a customer pays in monthly instalments.

A plan only says when the money is due. The dues themselves and the payments are in the
customer's account, like all others.
"""

from datetime import UTC, date, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core import Caller, every_store, fingerprint, lock, needs, one_store, today
from app.documents import next_number
from app.fields import MAX_AMOUNT, Note
from app.members import months_after
from app.money import record
from app.parties import PartyPayment, add_entry, find_party

router = APIRouter()

See = Annotated[Caller, needs("customers.instalments.view")]
Edit = Annotated[Caller, needs("customers.instalments.edit")]


class NewPlan(BaseModel):
    id: UUID
    party_id: UUID
    total: Annotated[int, Field(gt=0, le=MAX_AMOUNT)]
    count: Annotated[int, Field(ge=2, le=60)]
    first_due: date
    note: Note = ""


def shares(total: int, count: int) -> list[int]:
    """Whole rupees every month, and what is left over with the first."""
    each = total // count // 100 * 100
    if not each:
        raise HTTPException(422, "The amount is too small for so many instalments")
    return [total - each * (count - 1), *[each] * (count - 1)]


@router.get("/api/instalments")
def plans(caller: See):
    """Plans that still run, the most overdue first."""
    return caller.db.execute(
        "SELECT r.id, p.number, p.at, p.note, r.party_id, c.name, c.phone, r.total, r.paid, r.overdue, r.next_due, "
        "  (SELECT json_agg(json_build_object('due', i.due, 'amount', i.amount) ORDER BY i.due) "
        "   FROM instalments i WHERE i.plan_id = r.id) AS instalments "
        "FROM running_instalments r JOIN instalment_plans p ON p.id = r.id JOIN parties c ON c.id = r.party_id "
        "ORDER BY r.overdue DESC, r.next_due"
    ).fetchall()


@router.post("/api/instalments", status_code=204)
def add_plan(body: NewPlan, caller: Edit):
    request_hash = fingerprint(body)
    lock(caller, body.party_id)
    old = caller.db.execute("SELECT request_hash FROM instalment_plans WHERE id = %s", (body.id,)).fetchone()
    if old:
        if old["request_hash"] != request_hash:
            raise HTTPException(409, "Something different was already saved with this ID")
        return
    find_party(caller, body.party_id, "customer")
    if body.first_due < today():
        raise HTTPException(422, "The first instalment is in the past")
    free = caller.db.execute(
        "SELECT coalesce((SELECT sum(amount) FROM party_entries WHERE party_id = %(id)s), 0)::bigint "
        "  - coalesce((SELECT sum(total - paid) FROM running_instalments WHERE party_id = %(id)s), 0)::bigint AS n",
        {"id": body.party_id},
    ).fetchone()["n"]
    if body.total > free:
        raise HTTPException(409, f"Only ₹{max(free, 0) / 100:,.2f} is due and not in a plan yet. "
                                 "Sell on credit first, then make the plan.")
    amounts = shares(body.total, body.count)
    caller.db.execute(
        "INSERT INTO instalment_plans (id, business_id, party_id, number, total, note, user_id, request_hash) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
        (body.id, caller.business_id, body.party_id, next_number(caller, "EM", datetime.now(UTC)), body.total,
         body.note, caller.user_id, request_hash),
    )
    with caller.db.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO instalments VALUES (%s, %s, %s, %s)",
            [(caller.business_id, body.id, months_after(body.first_due, place), amount)
             for place, amount in enumerate(amounts)],
        )


@router.post("/api/instalments/{plan_id}/payments", status_code=204)
def pay(plan_id: UUID, body: PartyPayment, caller: Edit):
    """An ordinary payment of the customer that also counts for the plan."""
    lock(caller, plan_id)
    with every_store(caller):
        old = caller.db.execute(
            "SELECT e.amount, q.plan_id FROM party_entries e LEFT JOIN instalment_payments q ON q.entry_id = e.id "
            "WHERE e.id = %s", (body.id,)).fetchone()
    if old:
        if old != {"amount": -body.amount, "plan_id": plan_id}:
            raise HTTPException(409, "Something different was already saved with this ID")
        return
    plan = caller.db.execute("SELECT * FROM running_instalments WHERE id = %s", (plan_id,)).fetchone()
    if not plan:
        raise HTTPException(404, "This plan is paid or was ended")
    if body.amount > plan["total"] - plan["paid"]:
        raise HTTPException(422, f"Only ₹{(plan['total'] - plan['paid']) / 100:,.2f} is left on this plan")
    add_entry(caller, plan["party_id"], -body.amount, "payment", id=body.id, note=body.note or "Instalment")
    record(caller, one_store(caller), body.method, body.amount, "customer_payment",
           note=body.note or "Instalment", party_entry_id=body.id)
    caller.db.execute(
        "INSERT INTO instalment_payments VALUES (%s, %s, %s)", (caller.business_id, plan_id, body.id))


@router.post("/api/instalments/{plan_id}/end", status_code=204)
def end(plan_id: UUID, caller: Edit):
    """The customer still owes what is left, without the agreed dates."""
    if not caller.db.execute(
        "UPDATE instalment_plans SET ended_at = now() WHERE id = %s AND ended_at IS NULL", (plan_id,)
    ).rowcount:
        raise HTTPException(404, "Not found")
