"""Sales, gross profit and the GST summary."""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter

from app.core import Caller, between, day_start, every_store, needs, today
from app.documents import ADDS, BELOW_COST, LATE, SALE_KINDS
from app.items import LOW_STORES
from app.licences import licences
from app.money import NOT_CANCELLED

router = APIRouter()

SIGN = f"CASE WHEN d.kind IN {ADDS} THEN 1 ELSE -1 END"
SALES = f"d.kind IN {SALE_KINDS} AND d.at >= %(start)s AND d.at < %(end)s"
DAY = "(d.at AT TIME ZONE 'Asia/Kolkata')::date"
# Interstate bills above this, to people without a GSTIN, are listed one by one in GSTR-1.
LARGE_B2C = 100_000_00
BILLS, CREDITS, DEBITS = "'sale'", "'sale_return', 'sale_credit'", "'sale_debit'"


def dates(start: date, end: date) -> dict:
    first, last = between(start, end)
    return {"start": first, "end": last}


@router.get("/api/reports/today")
def today_summary(caller: Annotated[Caller, needs("reports.sales.view")]):
    start = day_start(today())
    one = caller.db.execute(
        "SELECT count(*) FILTER (WHERE kind = 'sale') AS bills, "
        "  coalesce(sum(total) FILTER (WHERE kind IN ('sale', 'sale_debit')), 0)::bigint AS sales, "
        "  coalesce(sum(total) FILTER (WHERE kind IN ('sale_return', 'sale_credit')), 0)::bigint AS returns, "
        "  count(*) FILTER (WHERE array_remove(flags, %s) <> '{}') AS to_check "
        f"FROM documents WHERE at >= %s AND kind IN {SALE_KINDS}",
        (None if caller.can("items.cost.view") else BELOW_COST, start),
    ).fetchone()
    one["received"] = caller.db.execute(
        "SELECT method, sum(amount)::bigint AS amount FROM money_entries "
        "WHERE at >= %s AND kind IN ('sale', 'refund', 'customer_payment', 'voucher', 'crate_deposit') "
        "GROUP BY method ORDER BY method", (start,),
    ).fetchall()
    if caller.can("stock.levels.view"):
        one["low_stock"] = caller.db.execute(
            "SELECT count(*) AS n FROM (SELECT coalesce(v.low_stock, i.low_stock) AS level, "
            "    coalesce((SELECT sum(m.qty) FROM stock_totals m WHERE m.item_id = i.id), 0) AS qty, "
            f"   {LOW_STORES} AS stores FROM items i "
            "  LEFT JOIN store_levels v ON v.item_id = i.id AND v.store_id = current_store() "
            "  WHERE i.active AND NOT i.is_service) low "
            "WHERE (level > 0 AND qty <= level) OR stores <> '{}'"
        ).fetchone()["n"]
    if caller.can("stores.list.view"):
        one["licences"] = licences(caller)
    for kind in ("customer", "supplier"):
        if caller.can(f"{kind}s.list.view"):
            one[f"{kind}_dues"] = caller.db.execute(
                "SELECT coalesce(sum(balance), 0)::bigint AS n FROM ("
                "  SELECT sum(e.amount) AS balance FROM party_entries e "
                "  JOIN parties p ON p.id = e.party_id WHERE p.kind = %s GROUP BY p.id) b "
                "WHERE balance > 0", (kind,),
            ).fetchone()["n"]
    return one


@router.get("/api/reports/sales")
def sales_report(
    start: date, end: date, by: Literal["day", "item", "category", "brand", "style", "cashier", "payment", "store", "customer", "beat"],
    caller: Annotated[Caller, needs("reports.sales.view")],
):
    period = dates(start, end)
    if by == "payment":
        return caller.db.execute(
            "SELECT method AS label, sum(amount)::bigint AS total FROM ("
            "  SELECT method, amount, at FROM money_entries WHERE kind IN ('sale', 'refund') "
            "  UNION ALL SELECT 'credit', -e.amount, e.at FROM voucher_entries e "
            "  JOIN documents d ON d.id = e.document_id "
            "  UNION ALL SELECT 'points', p.amount, p.at FROM point_entries p "
            "  JOIN documents d ON d.id = p.document_id WHERE p.kind = 'used') all_payments "
            "WHERE at >= %(start)s AND at < %(end)s GROUP BY method ORDER BY method", period,
        ).fetchall()
    if by in ("item", "category", "brand", "style"):
        label, group = ("i.name", "i.id") if by == "item" else (f"i.{by}", f"i.{by}")
        return caller.db.execute(
            f"SELECT {label} AS label, max(i.unit) AS unit, sum({SIGN} * l.qty)::bigint AS qty, "
            f"       sum({SIGN} * l.total)::bigint AS total "
            "FROM document_lines l JOIN documents d ON d.id = l.document_id "
            f"JOIN items i ON i.id = l.item_id WHERE {SALES} "
            f"GROUP BY {group} ORDER BY total DESC, 1", period,
        ).fetchall()
    label = {"day": DAY, "cashier": "u.name", "store": "s.name",
             "customer": "coalesce(p.name, '')", "beat": "coalesce(b.name, '')"}[by]
    group = {"day": DAY, "cashier": "u.id", "store": "s.id",
             "customer": "p.id", "beat": "b.id"}[by]
    return caller.db.execute(
        f"SELECT {label} AS label, count(*) FILTER (WHERE d.kind = 'sale') AS bills, "
        "  coalesce(sum(d.total) FILTER (WHERE d.kind IN ('sale', 'sale_debit')), 0)::bigint AS sales, "
        "  coalesce(sum(d.total) FILTER (WHERE d.kind IN ('sale_return', 'sale_credit')), 0)"
        "    ::bigint AS returns, "
        f" sum({SIGN} * d.total)::bigint AS total "
        f"FROM documents d JOIN users u ON u.id = d.user_id "
        f"JOIN stores s ON s.id = d.store_id LEFT JOIN parties p ON p.id = d.party_id "
        f"LEFT JOIN beats b ON b.id = p.beat_id WHERE {SALES} "
        f"GROUP BY {group} ORDER BY 1", period,
    ).fetchall()


@router.get("/api/reports/profit")
def profit_report(
    start: date, end: date, by: Literal["day", "item", "category", "brand", "style"],
    caller: Annotated[Caller, needs("reports.profit.view")],
):
    """Sales before tax, less what the goods cost. Lines with no known cost are left out
    of the profit and shown separately."""
    label, group = {"day": (DAY, DAY), "item": ("i.name", "i.id")}.get(by, (f"i.{by}", f"i.{by}"))
    return caller.db.execute(
        f"SELECT {label} AS label, "
        f"  coalesce(sum({SIGN} * l.taxable) FILTER (WHERE l.cost IS NOT NULL), 0)::bigint AS sales, "
        f"  coalesce(round(sum({SIGN} * l.cost * (l.qty + l.free) / 1000.0)), 0)::bigint AS cost, "
        f"  coalesce(sum({SIGN} * l.taxable) FILTER (WHERE l.cost IS NULL), 0)::bigint AS unknown_cost "
        "FROM document_lines l JOIN documents d ON d.id = l.document_id "
        f"JOIN items i ON i.id = l.item_id WHERE {SALES} GROUP BY {group} ORDER BY 1", dates(start, end),
    ).fetchall()


@router.get("/api/reports/gst")
def gst_report(start: date, end: date, caller: Annotated[Caller, needs("reports.gst.view")]):
    """The figures an accountant needs for GSTR-1 and GSTR-3B, laid out in that order.

    Purchases are counted by the date on the supplier's bill, or by the day they
    were entered when that month was already locked. Returns are filed for the
    whole GSTIN, so this covers every store whichever one is chosen.
    """
    with every_store(caller):
        return gst_figures(caller, start, end)


def gst_figures(caller: Caller, start: date, end: date) -> dict:
    period = dates(start, end) | {"large": LARGE_B2C, "first": start, "last": end, "late": LATE}
    sums = ", ".join(
        f"sum({SIGN} * l.{part})::bigint AS {part}" for part in ("taxable", "cgst", "sgst", "igst")
    )
    plain = ", ".join(f"sum(l.{part})::bigint AS {part}" for part in
                      ("taxable", "cgst", "sgst", "igst"))
    # A credit note made too late changes the dues but not the tax.
    counted = f"{SALES} AND NOT %(late)s = ANY (d.flags)"
    joined = "FROM document_lines l JOIN documents d ON d.id = l.document_id "
    # A return follows its bill: both sit in the same section.
    large = (
        "EXISTS (SELECT FROM documents b WHERE b.id = coalesce(d.original_id, d.id) "
        "AND b.igst > 0 AND b.total > %(large)s)"
    )

    def listing(kinds: str, where: str) -> list[dict]:
        return caller.db.execute(
            "SELECT d.number, d.at, d.party_name, d.party_gstin, d.place, d.total, "
            f"      o.number AS original_number, l.gst_bp, {plain} "
            f"{joined} LEFT JOIN documents o ON o.id = d.original_id "
            f"WHERE {counted} AND d.kind IN ({kinds}) AND {where} "
            "GROUP BY d.id, o.number, l.gst_bp ORDER BY d.at, d.number, l.gst_bp",
            period,
        ).fetchall()

    buyer = "CASE WHEN d.party_gstin IS NULL THEN 'B2C' ELSE 'B2B' END"
    return {
        "b2b": listing(BILLS, "d.party_gstin IS NOT NULL"),
        "b2b_debits": listing(DEBITS, "d.party_gstin IS NOT NULL"),
        "b2b_returns": listing(CREDITS, "d.party_gstin IS NOT NULL"),
        "b2c_large": listing(BILLS, f"d.party_gstin IS NULL AND {large}"),
        "b2c_large_debits": listing(DEBITS, f"d.party_gstin IS NULL AND {large}"),
        "b2c_large_returns": listing(CREDITS, f"d.party_gstin IS NULL AND {large}"),
        "b2c": caller.db.execute(
            f"SELECT d.place, l.gst_bp, {sums} {joined} "
            f"WHERE {counted} AND d.party_gstin IS NULL AND NOT {large} "
            "GROUP BY d.place, l.gst_bp ORDER BY d.place, l.gst_bp", period,
        ).fetchall(),
        "late": caller.db.execute(
            f"SELECT count(*) AS count, coalesce(sum(d.total), 0)::bigint AS total "
            f"FROM documents d WHERE {SALES} AND %(late)s = ANY (d.flags)", period,
        ).fetchone(),
        "hsn": caller.db.execute(
            f"SELECT {buyer} AS buyer, l.hsn, l.unit, l.gst_bp, sum({SIGN} * l.qty)::bigint AS qty, "
            f"      {sums} {joined} WHERE {counted} "
            "GROUP BY 1, l.hsn, l.unit, l.gst_bp ORDER BY 1, l.hsn, l.gst_bp", period,
        ).fetchall(),
        "documents": caller.db.execute(
            "SELECT min(d.kind) AS kind, split_part(d.number, '/', 1) AS series, min(d.number) AS first, "
            "  max(d.number) AS last, count(*) AS count, "
            "  max(split_part(d.number, '/', 3)::int) - min(split_part(d.number, '/', 3)::int) "
            "    + 1 - count(*) AS missing "
            f"FROM documents d WHERE {SALES} "
            "GROUP BY split_part(d.number, '/', 1), split_part(d.number, '/', 2) "
            "ORDER BY 1, 3", period,
        ).fetchall(),
        "purchases": caller.db.execute(
            f"SELECT l.gst_bp, {sums} {joined} WHERE "
            "  (d.kind = 'purchase' AND coalesce(d.tax_day, d.supplier_date) BETWEEN %(first)s AND %(last)s) OR "
            "  (d.kind LIKE 'purchase_%%' AND d.at >= %(start)s AND d.at < %(end)s) "
            "GROUP BY l.gst_bp ORDER BY l.gst_bp", period,
        ).fetchall(),
        "expenses": caller.db.execute(
            "SELECT t.gst_bp, t.reverse, t.claimed, sum(t.taxable)::bigint AS taxable, sum(t.cgst)::bigint AS cgst, "
            "  sum(t.sgst)::bigint AS sgst, sum(t.igst)::bigint AS igst "
            "FROM expense_taxes t JOIN money_entries m ON m.id = t.entry_id "
            f"WHERE t.tax_day BETWEEN %(first)s AND %(last)s AND {NOT_CANCELLED} "
            "GROUP BY t.reverse, t.claimed, t.gst_bp ORDER BY t.reverse, t.gst_bp", period,
        ).fetchall(),
    }
