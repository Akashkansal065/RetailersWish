"""Dues that a customer pays in monthly instalments.

A plan only says when the money is due. The dues themselves and the payments are in the
customer's account, like all others.

Interest that the shop itself asks for goes onto the bill as a debit note. GST counts it as part
of the price (section 15(2)(d) of the CGST Act), so it carries the GST of the goods.
"""

from datetime import UTC, date, datetime
from typing import Annotated
from uuid import UUID, uuid5

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core import Caller, every_store, fingerprint, lock, needs, one_store, today
from app.documents import TAKEN_OFF, lines_left, next_number
from app.fields import MAX_AMOUNT, Note
from app.members import months_after
from app.money import record
from app.notes import NoteLine, ValueNote, save_note
from app.parties import PartyPayment, add_entry, find_party
from app.taxes import divide

router = APIRouter()

See = Annotated[Caller, needs("customers.instalments.view")]
Edit = Annotated[Caller, needs("customers.instalments.edit")]


class NewPlan(BaseModel):
    id: UUID
    party_id: UUID
    total: Annotated[int, Field(gt=0, le=MAX_AMOUNT)]
    count: Annotated[int, Field(ge=2, le=60)]
    first_due: date
    rate_bp: Annotated[int, Field(ge=0, le=6000)] = 0  # interest for a year, on the whole amount
    bill_id: UUID | None = None  # gets the interest
    note: Note = ""


def shares(total: int, count: int) -> list[int]:
    """Whole rupees every month, and what is left over with the first."""
    each = total // count // 100 * 100
    if not each:
        raise HTTPException(422, "The amount is too small for so many instalments")
    return [total - each * (count - 1), *[each] * (count - 1)]


def interest_on(total: int, rate_bp: int, months: int) -> int:
    """At a flat rate, in whole rupees."""
    return divide(total * rate_bp * months, 12 * 10000 * 100) * 100


def not_begun(interest: int, dues: list[date]) -> int:
    """The interest for months that have not begun yet, in whole rupees."""
    later = sum(due > today() for due in dues) - 1  # The first of these is for the month that runs now.
    return interest * max(later, 0) // len(dues) // 100 * 100


def change_interest(caller: Caller, plan_id: UUID, bill_id: UUID, amount: int, change: str) -> int:
    """Add interest to a bill or take it off, spread over its lines. Returns what the note came to."""
    lock(caller, bill_id)
    left = {row["line"]: sum(row[part] - row[f"r_{part}"] for part in ("taxable", "cgst", "sgst", "igst"))
            for row in lines_left(caller, bill_id)}
    whole = sum(left.values())
    if change == "less":
        amount = min(amount, whole)
    lines, seen, given = [], 0, 0
    for line, value in left.items():
        seen += value
        share = amount * seen // whole - given if whole else 0
        given += share
        if share:
            lines.append(NoteLine(line=line, amount=share))
    if lines:
        save_note(caller, ValueNote(
            id=uuid5(plan_id, change), original_id=bill_id, change=change, lines=lines,
            note="Interest on instalments" if change == "more" else "Interest for months that did not begin"), "sale")
    return given


@router.get("/api/instalments/bills/{party_id}")
def bills_with_dues(party_id: UUID, caller: Edit):
    """Bills that were not paid in full at once, for choosing where interest goes."""
    return caller.db.execute(
        f"SELECT d.id, d.number, d.at, d.total - {TAKEN_OFF} AS total FROM documents d "
        f"WHERE d.kind = 'sale' AND d.party_id = %s AND d.total > {TAKEN_OFF} "
        "  AND EXISTS (SELECT FROM party_entries e WHERE e.document_id = d.id AND e.amount > 0) "
        "ORDER BY d.at DESC LIMIT 100", (party_id,)).fetchall()


@router.get("/api/instalments")
def plans(caller: See):
    """Plans that still run, the most overdue first."""
    rows = caller.db.execute(
        "SELECT r.id, p.number, p.at, p.note, p.rate_bp, p.interest, r.party_id, c.name, c.phone, r.total, r.paid, r.overdue, r.next_due, "
        "  (SELECT json_agg(json_build_object('due', i.due, 'amount', i.amount) ORDER BY i.due) "
        "   FROM instalments i WHERE i.plan_id = r.id) AS instalments "
        "FROM running_instalments r JOIN instalment_plans p ON p.id = r.id JOIN parties c ON c.id = r.party_id "
        "ORDER BY r.overdue DESC, r.next_due"
    ).fetchall()
    return [row | {"not_begun": not_begun(
        row["interest"], [date.fromisoformat(one["due"]) for one in row["instalments"]])} for row in rows]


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
    interest = interest_on(body.total, body.rate_bp, body.count)
    if interest:
        bill = next((one for one in bills_with_dues(body.party_id, caller) if one["id"] == body.bill_id), None)
        if not bill:
            raise HTTPException(422, "Choose the bill that the interest is for")
        if body.total > bill["total"]:
            raise HTTPException(422, "The amount is more than this bill. Make a plan for each bill.")
        change_interest(caller, body.id, body.bill_id, interest, "more")
    amounts = shares(body.total + interest, body.count)
    caller.db.execute(
        "INSERT INTO instalment_plans (id, business_id, party_id, number, total, note, user_id, request_hash, rate_bp, interest, bill_id) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (body.id, caller.business_id, body.party_id, next_number(caller, "EM", datetime.now(UTC)), body.total + interest,
         body.note, caller.user_id, request_hash, body.rate_bp, interest, body.bill_id if interest else None),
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
    """The customer still owes what is left, without the agreed dates and without interest for
    the months that have not begun."""
    lock(caller, plan_id)
    plan = caller.db.execute(
        "UPDATE instalment_plans SET ended_at = now() WHERE id IN (SELECT id FROM running_instalments WHERE id = %s) "
        "RETURNING interest, bill_id, ARRAY(SELECT due FROM instalments WHERE plan_id = instalment_plans.id) AS dues",
        (plan_id,)).fetchone()
    if not plan:
        raise HTTPException(404, "Not found")
    if off := not_begun(plan["interest"], plan["dues"]):
        change_interest(caller, plan_id, plan["bill_id"], off, "less")
