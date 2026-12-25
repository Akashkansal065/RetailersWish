"""What each person did that can hide a loss: discounts, returns, stock taken off, cancelled
entries, lower prices, and cash that did not match. Most of it is honest work, so this only
puts people side by side and leaves the judgement to the owner."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter

from app.core import Caller, needs
from app.documents import BELOW_COST
from app.reports import dates
from app.shifts import LISTING

router = APIRouter()

PERIOD = "at >= %(start)s AND at < %(end)s"

# Discounts that a person typed, without the shop's own offers.
TYPED = (
    "((SELECT coalesce(sum(l.discount), 0) FROM document_lines l WHERE l.document_id = d.id) "
    " - (SELECT coalesce(sum(o.amount), 0) FROM document_offers o WHERE o.document_id = d.id))"
)
# Goods are counted at today's selling price, so that nobody learns the cost price here.
# Expired and broken goods are in it too.
WRITTEN_OFF = (
    "SELECT m.id, m.user_id, m.store_id, m.at, i.name, i.unit, -m.qty AS qty, m.note, round(-m.qty * i.price / 1000.0)::bigint AS amount "
    "FROM stock_moves m JOIN items i ON i.id = m.item_id WHERE m.kind = 'adjustment' AND m.qty < 0 AND m.at >= %(start)s AND m.at < %(end)s"
)
# The change log says who lowered a price and when.
PRICE_CUTS = (
    "SELECT c.id, c.user_id, c.at, i.name, (c.before ->> 'price')::bigint AS old, (c.after ->> 'price')::bigint AS new "
    "FROM change_log c JOIN items i ON i.id = c.row_id WHERE c.table_name = 'items' AND c.action = 'update' "
    "AND c.at >= %(start)s AND c.at < %(end)s AND (c.after ->> 'price')::bigint < (c.before ->> 'price')::bigint "
    # Prices belong to the whole business, not to one store.
    "AND current_store() IS NULL"
)

# A cashier's cash at the end of a shift, against what they took. As the list of shifts works it out.
ENDED = (
    "SELECT id, user_id, store_id, ended_at AS at, note, cash - (took_cash + opening - to_safe) AS difference "
    f"FROM ({LISTING} WHERE e.at >= %(start)s AND e.at < %(end)s) s"
)
# Dues that a person gave up and nobody put back. Customers belong to the whole business.
LET_GO = (
    "SELECT e.id, e.user_id, e.at, p.name || CASE WHEN e.note <> '' THEN ', ' || e.note ELSE '' END AS text, -e.amount AS amount "
    "FROM party_entries e JOIN parties p ON p.id = e.party_id WHERE e.kind = 'let_go' AND e.amount < 0 AND p.kind = 'customer' "
    "AND e.at >= %(start)s AND e.at < %(end)s AND current_store() IS NULL "
    "AND NOT EXISTS (SELECT FROM party_entries x WHERE x.reverses = e.id)"
)

PEOPLE = {
    "sales": (
        "SELECT d.user_id, count(*) AS bills, sum(d.total)::bigint AS sales, "
        f"  sum({TYPED})::bigint AS discounts, "
        "  count(*) FILTER (WHERE array_remove(d.flags, %(hidden)s) <> '{}') AS to_check "
        "FROM documents d WHERE d.kind = 'sale' AND d.at >= %(start)s AND d.at < %(end)s GROUP BY d.user_id"
    ),
    "returns": (
        "SELECT user_id, count(*) AS returns, sum(total)::bigint AS returned FROM documents "
        f"WHERE kind IN ('sale_return', 'sale_credit') AND {PERIOD} GROUP BY user_id"
    ),
    "refunds": (
        "SELECT user_id, -sum(amount)::bigint AS cash_refunds FROM money_entries "
        f"WHERE kind = 'refund' AND method = 'cash' AND {PERIOD} GROUP BY user_id"
    ),
    "cancelled": (
        "SELECT user_id, count(*) AS cancelled, sum(abs(amount))::bigint AS cancelled_amount FROM money_entries "
        f"WHERE kind = 'reversal' AND {PERIOD} GROUP BY user_id"
    ),
    "stock": f"SELECT user_id, sum(amount)::bigint AS written_off FROM ({WRITTEN_OFF}) w GROUP BY user_id",
    "prices": f"SELECT user_id, count(*) AS price_cuts FROM ({PRICE_CUTS}) p GROUP BY user_id",
    "shifts": (
        "SELECT user_id, count(*) AS shifts, sum(least(difference, 0))::bigint AS short, "
        f"  sum(greatest(difference, 0))::bigint AS over FROM ({ENDED}) s GROUP BY user_id"
    ),
    "let_go": f"SELECT user_id, sum(amount)::bigint AS let_go FROM ({LET_GO}) e GROUP BY user_id",
    "asked": (
        "SELECT a.user_id, count(*) AS asked, count(*) FILTER (WHERE s.step = 'refused') AS refused "
        "FROM approvals a LEFT JOIN approval_steps s ON s.approval_id = a.id AND s.step <> 'used' "
        "WHERE a.at >= %(start)s AND a.at < %(end)s GROUP BY a.user_id"
    ),
}

# The single events behind the totals, each as (key, person, store, time, kind, text, amount, document).
EVENTS = " UNION ALL ".join([
    ("SELECT 'd' || d.id, d.user_id, d.store_id, d.at, 'discount', d.number || CASE WHEN d.party_name <> '' THEN ', ' || d.party_name ELSE '' END, "
    f"  {TYPED}::bigint, d.id FROM documents d WHERE d.kind = 'sale' AND d.at >= %(start)s AND d.at < %(end)s AND {TYPED} > 0"),
    ("SELECT 'r' || d.id, d.user_id, d.store_id, d.at, 'return', d.number || ' on ' || o.number || CASE WHEN d.note <> '' THEN ', ' || d.note ELSE '' END, "
    "  d.total, d.id FROM documents d JOIN documents o ON o.id = d.original_id "
    "WHERE d.kind IN ('sale_return', 'sale_credit') AND d.at >= %(start)s AND d.at < %(end)s"),
    ("SELECT 'm' || id, user_id, store_id, at, 'cancelled', concat_ws(', ', nullif(category, ''), nullif(note, '')), abs(amount), NULL::uuid "
    f"FROM money_entries WHERE kind = 'reversal' AND {PERIOD}"),
    ("SELECT 's' || w.id, w.user_id, w.store_id, w.at, 'stock', trim_scale(w.qty / 1000.0) || ' ' || w.unit || ' ' || w.name || ', ' || w.note, w.amount, NULL::uuid "
    f"FROM ({WRITTEN_OFF}) w"),
    ("SELECT 'p' || p.id, p.user_id, NULL::uuid, p.at, 'price', p.name || ', from ₹' || trim_scale(p.old / 100.0) || ' to ₹' || trim_scale(p.new / 100.0), "
    f"  p.old - p.new, NULL::uuid FROM ({PRICE_CUTS}) p"),
    ("SELECT 'c' || id, user_id, store_id, at, CASE WHEN difference < 0 THEN 'short' ELSE 'over' END, note, abs(difference)::bigint, NULL::uuid "
    f"FROM ({ENDED}) s WHERE difference <> 0"),
    f"SELECT 'l' || id, user_id, NULL::uuid, at, 'let_go', text, amount, NULL::uuid FROM ({LET_GO}) e",
    ("SELECT 'a' || a.id, a.user_id, a.store_id, a.at, 'refused', a.text || CASE WHEN s.note <> '' THEN '. Answer: ' || s.note ELSE '' END, NULL::bigint, NULL::uuid "
    "FROM approvals a JOIN approval_steps s ON s.approval_id = a.id AND s.step = 'refused' WHERE a.at >= %(start)s AND a.at < %(end)s"),
])
MOST = 1000


@router.get("/api/reports/unusual")
def unusual(start: date, end: date, caller: Annotated[Caller, needs("reports.unusual.view")]):
    period = dates(start, end) | {"hidden": None if caller.can("items.cost.view") else BELOW_COST, "most": MOST}
    people: dict = {}
    for query in PEOPLE.values():
        for row in caller.db.execute(query, period).fetchall():
            people.setdefault(row.pop("user_id"), {}).update(row)
    names = {row["id"]: row["name"] for row in caller.db.execute("SELECT id, name FROM users").fetchall()}
    return {
        "people": sorted(({"id": one, "name": names[one], **row} for one, row in people.items() if one in names),
                         key=lambda row: row["name"].lower()),
        "events": caller.db.execute(
            "SELECT e.id, e.at, e.user_id, u.name AS by, coalesce(s.name, '') AS store, e.kind, e.text, e.amount, e.document_id "
            f"FROM ({EVENTS}) e (id, user_id, store_id, at, kind, text, amount, document_id) "
            "JOIN users u ON u.id = e.user_id LEFT JOIN stores s ON s.id = e.store_id "
            "ORDER BY e.at DESC LIMIT %(most)s", period,
        ).fetchall(),
    }
