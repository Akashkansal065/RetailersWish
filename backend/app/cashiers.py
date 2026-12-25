"""What each cashier gave away or took back, side by side, so that an owner sees who is unlike the others.
It proves nothing: whoever works at the returns desk makes more returns."""

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter

from app.core import IST, Caller, needs
from app.documents import BELOW_COST
from app.reports import SALES, dates
from app.sales import OTHER_PRICE, TOO_MUCH_OFF
from app.shifts import LISTING

router = APIRouter()

See = Annotated[Caller, needs("reports.sales.view")]

# What the cashier took off by hand. Offers of the shop are not theirs.
BY_HAND = "(d.discount - coalesce((SELECT sum(o.amount) FROM document_offers o WHERE o.document_id = d.id), 0))"
SAME_DAY = "(d.kind = 'sale_return' AND (b.at AT TIME ZONE 'Asia/Kolkata')::date = (d.at AT TIME ZONE 'Asia/Kolkata')::date)"
LEAST = 5  # so many before a share says anything
# A share is odd when it is more than twice that of all the others together.
SHARES = {"discount": ("sales", "discounted"), "returned": ("sales", "returns"), "price_changed": ("bills", "price_changed"),
          "same_day": ("bills", "same_day")}


@router.get("/api/reports/cashiers")
def cashiers(start: date, end: date, caller: See):
    period = dates(start, end) | {"price": OTHER_PRICE, "limit": TOO_MUCH_OFF, "cost": BELOW_COST}
    rows = caller.db.execute(
        "SELECT u.id, u.name, count(*) FILTER (WHERE d.kind = 'sale') AS bills, "
        "  coalesce(sum(d.total) FILTER (WHERE d.kind = 'sale'), 0)::bigint AS sales, "
        f" coalesce(sum({BY_HAND}) FILTER (WHERE d.kind = 'sale'), 0)::bigint AS discount, "
        f" count(*) FILTER (WHERE d.kind = 'sale' AND {BY_HAND} > 0) AS discounted, "
        "  count(*) FILTER (WHERE %(limit)s = ANY (d.flags)) AS over_limit, "
        "  count(*) FILTER (WHERE %(price)s = ANY (d.flags)) AS price_changed, "
        "  count(*) FILTER (WHERE %(cost)s = ANY (d.flags)) AS below_cost, "
        "  count(*) FILTER (WHERE d.kind = 'sale_return') AS returns, "
        "  coalesce(sum(d.total) FILTER (WHERE d.kind = 'sale_return'), 0)::bigint AS returned, "
        f" count(*) FILTER (WHERE {SAME_DAY}) AS same_day "
        "FROM documents d JOIN users u ON u.id = d.user_id LEFT JOIN documents b ON b.id = d.original_id "
        f"WHERE {SALES} GROUP BY u.id ORDER BY u.name", period).fetchall()
    short = {}
    if caller.can("money.closing.view"):
        for one in caller.db.execute(LISTING + "WHERE e.at >= %(start)s AND e.at < %(end)s", period):
            short[one["user_id"]] = short.get(one["user_id"], 0) + one["cash"] - (one["opening"] + one["took_cash"] - one["to_safe"])
    for row in rows:
        row["drawer"] = short.get(row["id"])
        if not caller.can("items.cost.view"):
            del row["below_cost"]
        row["odd"] = [field for field, (whole, count) in SHARES.items() if row[count] >= LEAST and unlike(row, rows, field, whole)]
    return rows


def unlike(row: dict, rows: list[dict], field: str, whole: str) -> bool:
    others = [one for one in rows if one is not row]
    theirs, base = sum(one[field] for one in others), sum(one[whole] for one in others)
    return base > 0 and row[field] * base > 2 * theirs * row[whole]


@router.get("/api/reports/cashiers/{user_id}")
def their_bills(user_id: UUID, start: date, end: date, caller: See):
    """The bills behind those figures, the newest first."""
    rows = caller.db.execute(
        f"SELECT d.id, d.kind, d.number, d.at, d.party_name, d.total, CASE WHEN d.kind = 'sale' THEN {BY_HAND} ELSE 0 END::bigint AS discount, "
        "  d.flags, b.number AS original_number, b.at AS sold_at FROM documents d LEFT JOIN documents b ON b.id = d.original_id "
        f"WHERE {SALES} AND d.user_id = %(who)s AND (d.kind = 'sale_return' OR (d.kind = 'sale' AND ({BY_HAND} > 0 OR d.flags && %(flags)s))) "
        "ORDER BY d.at DESC LIMIT 1000", dates(start, end) | {"who": user_id, "flags": [OTHER_PRICE, TOO_MUCH_OFF, BELOW_COST]}).fetchall()
    for row in rows:
        sold = row.pop("sold_at")
        row["same_day"] = sold is not None and sold.astimezone(IST).date() == row["at"].astimezone(IST).date()
        if not caller.can("items.cost.view"):
            row["flags"] = [flag for flag in row["flags"] if flag != BELOW_COST]
    return rows
