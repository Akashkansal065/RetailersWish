"""How much money the business will have in the coming weeks.

The forecast adds up what is known (dues with a date, cheques, planned money) and what is usual
(sales, expenses of the last month). It is an estimate, and says what it leaves out.
"""

from calendar import monthrange
from datetime import date, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.accounts import all_accounts, balances
from app.core import Caller, day_start, every_store, lock, needs, today
from app.fields import MAX_AMOUNT, Name
from app.money import EQUIPMENT, next_time

router = APIRouter()

PACE_DAYS = 56  # The usual pace is that of the last eight whole weeks.
SUPPLIER_DAYS = 30  # When no days are agreed with a supplier.
GST_DAY = 20  # GSTR-3B, with the payment, is due by this day of the next month.

# A cheque that went to the bank has changed the dues and the money already.
CHEQUES = (
    "SELECT c.party_id, p.kind, p.name AS party, c.number, c.day, c.amount FROM cheques c "
    "JOIN parties p ON p.id = c.party_id WHERE c.state = 'waiting' ORDER BY c.day"
)


def later(day: date, months: int) -> date:
    """The same day of a later month, or its last day when that month is shorter."""
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return date(year, month + 1, min(day.day, monthrange(year, month + 1)[1]))


def usual_pace(caller: Caller, now: date) -> dict:
    """Paise per day that came in or went out, by kind. Cancelled entries take themselves off."""
    row = caller.db.execute(
        "SELECT min((at AT TIME ZONE 'Asia/Kolkata')::date) AS first FROM money_entries").fetchone()
    days = min((now - row["first"]).days, PACE_DAYS) if row["first"] else 0
    if days < 7:
        return {"days": days, "sales": 0, "customers": 0, "suppliers": 0}
    sums = {one["kind"]: one["amount"] for one in caller.db.execute(
        "SELECT coalesce(o.kind, m.kind) AS kind, sum(m.amount)::bigint AS amount FROM money_entries m "
        "LEFT JOIN money_entries o ON o.id = m.reverses WHERE m.at >= %s AND m.at < %s GROUP BY 1",
        (day_start(now - timedelta(days=days)), day_start(now)))}
    return {
        "days": days,
        "sales": sum(sums.get(kind, 0) for kind in ("sale", "refund", "voucher")) / days,
        "customers": max(sums.get("customer_payment", 0), 0) / days,
        "suppliers": min(sums.get("supplier_payment", 0) + sums.get("purchase", 0), 0) / days,
    }


def open_dues(caller: Caller) -> list[dict]:
    """The parts of every balance by the day they arose. Payments settled the oldest first."""
    return caller.db.execute(
        "SELECT p.id, p.kind, p.name, p.credit_days, (x.at AT TIME ZONE 'Asia/Kolkata')::date AS day, "
        "  least(x.amount, x.balance - x.newer)::bigint AS amount FROM ("
        "  SELECT e.party_id, e.at, e.id, e.amount, b.balance, coalesce(sum(e.amount) OVER (PARTITION BY e.party_id "
        "    ORDER BY e.at DESC, e.id DESC ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING), 0) AS newer "
        "  FROM party_entries e JOIN (SELECT party_id, sum(amount) AS balance FROM party_entries "
        "    GROUP BY party_id HAVING sum(amount) > 0) b ON b.party_id = e.party_id "
        "  WHERE e.amount > 0 AND e.kind <> 'reversal') x JOIN parties p ON p.id = x.party_id "
        "WHERE x.newer < x.balance ORDER BY x.at, x.id"
    ).fetchall()


def instalments(caller: Caller, now: date, promised: dict[UUID, int]) -> tuple[list[dict], int]:
    """What customers still pay by instalments, and how much of it is late. A cheque covers the
    first ones. All of it counts as promised, so that the dues do not bring it a second time."""
    cheques, found, late = dict(promised), [], 0
    for one in caller.db.execute(
        "SELECT r.party_id, p.name, i.due, least(i.amount, sum(i.amount) OVER (PARTITION BY r.id ORDER BY i.due) "
        "  - r.paid)::bigint AS amount FROM running_instalments r JOIN parties p ON p.id = r.party_id "
        "JOIN instalments i ON i.plan_id = r.id ORDER BY i.due, r.id"
    ):
        if one["amount"] <= 0:
            continue
        party = one["party_id"]
        covered = min(cheques.get(party, 0), one["amount"])
        cheques[party] = cheques.get(party, 0) - covered
        if not (left := one["amount"] - covered):
            continue
        promised[party] = promised.get(party, 0) + left
        if one["due"] < now:
            late += left
        else:
            found.append({"day": one["due"], "kind": "instalment", "name": one["name"], "amount": left})
    return found, late


def expected_dues(caller: Caller, now: date, promised: dict[UUID, int]) -> tuple[list[dict], int, int]:
    """Dues with the day they should be paid, without what a cheque already covers. Also the
    customers' money that is late or has no date, which nobody should count on."""
    found, late, undated = [], 0, 0
    for due in open_dues(caller):
        covered = min(promised.get(due["id"], 0), due["amount"])
        promised[due["id"]] = promised.get(due["id"], 0) - covered
        if not (left := due["amount"] - covered):
            continue
        days = due["credit_days"]
        if due["kind"] == "customer":
            if days is None:
                undated += left
            elif (day := due["day"] + timedelta(days=days)) < now:
                late += left
            else:
                found.append({"day": day, "kind": "customer", "name": due["name"], "amount": left})
        else:
            day = due["day"] + timedelta(days=SUPPLIER_DAYS if days is None else days)
            found.append({"day": max(day, now), "kind": "supplier", "name": due["name"], "amount": -left})
    return found, late, undated


def usual_expenses(caller: Caller, now: date, end: date) -> list[dict]:
    """Every expense and salary of the last month comes again on the same day of the month.
    Those that enter themselves every month are known exactly."""
    monthly = caller.db.execute(
        "SELECT store_id, category, amount, day, next_on FROM repeating_expenses WHERE active").fetchall()
    known = {(one["store_id"], one["category"], -one["amount"]) for one in monthly}
    rows = caller.db.execute(
        "SELECT (m.at AT TIME ZONE 'Asia/Kolkata')::date AS day, m.store_id, m.category, m.amount FROM money_entries m "
        "WHERE m.kind IN ('expense', 'salary', 'staff_advance') AND m.category <> ALL(%s) "
        "AND m.at >= %s AND NOT EXISTS (SELECT FROM money_entries r WHERE r.reverses = m.id)",
        (["Cash put in the bank", EQUIPMENT], day_start(later(now, -1) + timedelta(days=1)))).fetchall()
    found = [
        {"day": day, "amount": row["amount"]} for row in rows for months in range(1, 5)
        if (row["store_id"], row["category"], row["amount"]) not in known
        and now < (day := later(row["day"], months)) <= end
    ]
    for one in monthly:
        day = one["next_on"]
        while day <= end:
            found.append({"day": max(day, now), "amount": -one["amount"]})
            day = next_time(one["day"], day)
    return found


def gst_due(caller: Caller, now: date, end: date) -> list[dict]:
    """GST of last month less what was paid this month, and the same again in later months."""
    if caller.db.execute("SELECT gst_scheme FROM businesses").fetchone()["gst_scheme"] != "regular":
        return []
    month = now.replace(day=1)
    row = caller.db.execute(
        "SELECT coalesce(-sum(amount) FILTER (WHERE source <> 'journal' AND at < %(month)s), 0)::bigint AS tax, "
        "  coalesce(sum(amount) FILTER (WHERE source = 'journal' AND at >= %(month)s), 0)::bigint AS paid "
        "FROM postings WHERE at >= %(before)s AND account = ANY(%(accounts)s)",
        {"month": day_start(month), "before": day_start(later(month, -1)),
         "accounts": [f"{side}_{tax}" for side in ("out", "in") for tax in ("cgst", "sgst", "igst")]
         + ["reverse_due"]},
    ).fetchone()
    found = []
    for months in range(5):
        day = later(month, months).replace(day=GST_DAY)
        amount = row["tax"] - (max(row["paid"], 0) if months == 0 else 0)
        if now <= day <= end and amount > 0:
            found.append({"day": day, "kind": "gst", "name": "GST of the month before", "amount": -amount})
    return found


def planned(caller: Caller, now: date, end: date) -> list[dict]:
    found = []
    for row in caller.db.execute("SELECT name, day, monthly, amount FROM cash_plans"):
        times = range((end.year - row["day"].year) * 12 + end.month - row["day"].month + 1) if row["monthly"] else [0]
        for months in times:
            if now <= (day := later(row["day"], months)) <= end:
                found.append({"day": day, "kind": "plan", "name": row["name"], "amount": row["amount"]})
    return found


def repeating(caller: Caller, now: date, end: date, money: set[str]) -> list[dict]:
    """Journal entries that enter themselves every month and move money, such as a loan instalment."""
    found = []
    for row in caller.db.execute("SELECT note, lines, day, next_on FROM repeating_journals WHERE active"):
        amount = sum(line["amount"] for line in row["lines"] if line["account"] in money)
        day = row["next_on"]
        while amount and day <= end:
            found.append({"day": max(day, now), "kind": "plan", "name": row["note"], "amount": amount})
            day = next_time(row["day"], day)
    return found


@router.get("/api/forecast")
def forecast(caller: Annotated[Caller, needs("money.forecast.view")], weeks: Annotated[int, Query(ge=4, le=13)] = 8):
    now = today()
    end = now + timedelta(days=7 * weeks - 1)
    with every_store(caller):
        known = all_accounts(caller)
        amounts = balances(caller, day_start(now + timedelta(days=1)))
        ours = {code for code, one in known.items() if one["group"] == "bank" or code in ("upi", "card")}
        money = [{"name": known[code]["name"], "amount": amount} for code, amount in amounts.items() if code in ours]
        cheques = caller.db.execute(CHEQUES).fetchall()
        promised: dict[UUID, int] = {}
        dated = []
        for row in cheques:
            promised[row["party_id"]] = promised.get(row["party_id"], 0) + row["amount"]
            dated.append({
                "day": max(row["day"], now), "kind": f"cheque_{row['kind']}", "name": f"{row['party']}, cheque {row['number']}",
                "amount": row["amount"] if row["kind"] == "customer" else -row["amount"]})
        parts, late_parts = instalments(caller, now, promised)
        dues, late, undated = expected_dues(caller, now, promised)
        late += late_parts
        dated += parts + dues + gst_due(caller, now, end) + planned(caller, now, end) + repeating(caller, now, end, ours)
        pace = usual_pace(caller, now)
        expenses = usual_expenses(caller, now, end)
    balance = start = sum(one["amount"] for one in money)
    rows = []
    for week in range(weeks):
        first = now + timedelta(days=7 * week)
        last = first + timedelta(days=6)

        def total(*kinds: str, since=first, until=last) -> int:
            return sum(one["amount"] for one in dated if one["kind"] in kinds and since <= one["day"] <= until)

        row = {
            "start": first, "end": last, "sales": round(pace["sales"] * 7),
            # New bills on credit will follow, so a week never has less than usual.
            "customers": max(total("customer", "cheque_customer", "instalment"), round(pace["customers"] * 7)),
            "suppliers": min(total("supplier", "cheque_supplier"), round(pace["suppliers"] * 7)),
            "expenses": sum(one["amount"] for one in expenses if first <= one["day"] <= last),
            "gst": total("gst"), "planned": total("plan"),
        }
        balance += sum(value for key, value in row.items() if key not in ("start", "end"))
        rows.append(row | {"balance": balance})
    return {
        "money": sorted(money, key=lambda one: -one["amount"]), "now": start, "weeks": rows, "late": late, "undated": undated,
        "pace_days": pace["days"],
        "dated": sorted((one for one in dated if one["day"] <= end), key=lambda one: (one["day"], one["amount"]))[:300],
    }


# ---- Planned money ----


class Plan(BaseModel):
    name: Name
    day: date
    monthly: bool = False
    amount: Annotated[int, Field(ge=-MAX_AMOUNT, le=MAX_AMOUNT)]  # money in is positive


@router.get("/api/cash-plans")
def plans(caller: Annotated[Caller, needs("money.forecast.view")]):
    return caller.db.execute("SELECT id, name, day, monthly, amount FROM cash_plans ORDER BY day, name").fetchall()


@router.put("/api/cash-plans/{plan_id}", status_code=204)
def save_plan(plan_id: UUID, body: Plan, caller: Annotated[Caller, needs("money.forecast.edit")]):
    if not body.amount:
        raise HTTPException(422, "Enter an amount")
    if not 2000 <= body.day.year <= 2100:
        raise HTTPException(422, "The date is wrong")
    lock(caller, plan_id)
    values = (body.name, body.day, body.monthly, body.amount)
    if not caller.db.execute(
        "UPDATE cash_plans SET name = %s, day = %s, monthly = %s, amount = %s WHERE id = %s", (*values, plan_id)
    ).rowcount:
        caller.db.execute("INSERT INTO cash_plans (id, business_id, name, day, monthly, amount) VALUES (%s, %s, %s, %s, %s, %s)",
                          (plan_id, caller.business_id, *values))


@router.delete("/api/cash-plans/{plan_id}", status_code=204)
def drop_plan(plan_id: UUID, caller: Annotated[Caller, needs("money.forecast.edit")]):
    caller.db.execute("DELETE FROM cash_plans WHERE id = %s", (plan_id,))
