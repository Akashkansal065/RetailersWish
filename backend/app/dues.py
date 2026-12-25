"""Who owes how much, and for how long.

Payments settle the oldest dues first. So what is older than some days is the balance
less whatever was added since. A cancelled payment brings back old dues, not new ones.
"""

from typing import Annotated, Literal

from fastapi import APIRouter

from app.core import Caller, every_store, needs

router = APIRouter()


def older_than(days: str) -> str:
    """SQL for the dues of party p that are older than this many days."""
    return (
        "greatest(coalesce((SELECT sum(x.amount) - coalesce(sum(x.amount) FILTER (WHERE x.amount > 0 "
        f"  AND x.kind <> 'reversal' AND x.at >= now() - make_interval(days => {days})), 0) "
        "  FROM party_entries x WHERE x.party_id = p.id), 0), 0)::bigint"
    )


# What party p should have paid by now. Nothing when no credit days are agreed.
# Dues in an instalment plan follow the dates of the plan instead.
_PLANS = "coalesce((SELECT sum({}) FROM running_instalments n WHERE n.party_id = p.id), 0)::bigint"
OVERDUE = (
    f"greatest({_PLANS.format('n.overdue')}, CASE WHEN p.credit_days IS NULL THEN 0 "
    f"ELSE {older_than('p.credit_days')} - {_PLANS.format('n.later')} END)::bigint"
)


# A few rupees do not stop anyone's credit. Customers without a limit of their own have the shop's.
COUNTS_AS_OVERDUE = f"(SELECT CASE WHEN x.n > b.overdue_ignore THEN x.n ELSE 0 END FROM (SELECT {OVERDUE} AS n) x CROSS JOIN businesses b)"
LIMIT = "coalesce(p.credit_limit, (SELECT usual_credit FROM businesses))"


def open_bills(db, party_id) -> list[dict]:
    """The bills that are not paid yet, the oldest first. Payments settle the oldest dues first, so
    what is still open is the newest part of the balance."""
    rows = db.execute(
        "SELECT e.at, e.amount, e.kind, d.id AS document_id, d.number, d.kind AS document_kind, d.due, d.supplier_ref, "
        "  sum(e.amount) OVER ()::bigint AS balance, sum(e.amount) FILTER (WHERE e.amount > 0 AND e.kind <> 'reversal') "
        "    OVER (ORDER BY e.at DESC, e.id)::bigint AS newer "
        "FROM party_entries e LEFT JOIN documents d ON d.id = e.document_id WHERE e.party_id = %s", (party_id,)).fetchall()
    found = []
    for row in rows:
        # newer is all that was added from this entry on, with the entry itself.
        left = min(row["amount"], row["balance"] - (row["newer"] or 0) + row["amount"])
        if row["amount"] > 0 and row["kind"] != "reversal" and left > 0:
            found.append({key: row[key] for key in ("at", "kind", "document_id", "number", "document_kind", "due", "supplier_ref")}
                         | {"amount": row["amount"], "left": left})
    return sorted(found, key=lambda one: one["at"])


@router.get("/api/reports/dues")
def dues(caller: Annotated[Caller, needs("reports.dues.view")],
         kind: Literal["customer", "supplier"] = "customer"):
    """Everyone with a balance. Each amount is older than that many days."""
    with every_store(caller):  # Dues belong to the whole business.
        return caller.db.execute(
            "SELECT * FROM (SELECT p.id, p.name, p.phone, p.credit_days, coalesce(b.name, '') AS beat, "
            "  coalesce((SELECT sum(amount) FROM party_entries e WHERE e.party_id = p.id), 0)::bigint AS balance, "
            f"  {OVERDUE} AS overdue, "
            f"  CASE WHEN p.credit_days IS NULL THEN 0 ELSE {older_than('greatest(p.credit_days - 7, 0)')} END AS within_7, {older_than('30')} AS over_30, {older_than('60')} AS over_60, "
            f"  {older_than('90')} AS over_90, "
            "  (SELECT max(at) FROM party_entries e WHERE e.party_id = p.id AND e.kind = 'payment') AS last_paid "
            "  FROM parties p LEFT JOIN beats b ON b.id = p.beat_id WHERE p.kind = %s) d "
            "WHERE balance > 0 ORDER BY over_90 DESC, over_60 DESC, over_30 DESC, balance DESC", (kind,),
        ).fetchall()
