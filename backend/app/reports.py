"""Sales, gross profit and the GST summary."""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter

from app.accounts import all_accounts
from app.core import Caller, between, day_start, every_store, needs, today
from app.documents import ADDS, BELOW_COST, LATE, SALE_KINDS
from app.items import LOW_STORES
from app.licences import licences
from app.money import NOT_CANCELLED
from app.registrations import chosen, registrations

router = APIRouter()

SIGN = f"CASE WHEN d.kind IN {ADDS} THEN 1 ELSE -1 END"
SALES = f"d.kind IN {SALE_KINDS} AND d.at >= %(start)s AND d.at < %(end)s"
DAY = "(d.at AT TIME ZONE 'Asia/Kolkata')::date"
# Interstate bills above this, to people without a GSTIN, are listed one by one in GSTR-1.
LARGE_B2C = 100_000_00
KEPT_TRANSFER = "NOT EXISTS (SELECT FROM transfer_receipts x WHERE x.transfer_id = t.id AND x.cancelled)"
TRANSFER_TOTAL = (
    "CROSS JOIN LATERAL (SELECT sum(w.taxable + w.cgst + w.sgst + w.igst)::bigint AS total FROM transfer_lines w WHERE w.transfer_id = t.id) w"
)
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
    start: date, end: date,
    by: Literal["day", "item", "category", "brand", "style", "customer", "salesperson", "beat", "store"],
    caller: Annotated[Caller, needs("reports.profit.view")],
):
    """Sales before tax, less what the goods cost. Lines with no known cost are left out
    of the profit and shown separately."""
    label, group = {
        "day": (DAY, DAY), "item": ("i.name", "i.id"), "customer": ("coalesce(p.name, '')", "p.id"), "store": ("s.name", "s.id"),
        "salesperson": ("coalesce(q.name, '')", "q.id"), "beat": ("coalesce(b.name, '')", "b.id"),
    }.get(by, (f"i.{by}", f"i.{by}"))
    return caller.db.execute(
        f"SELECT {label} AS label, "
        f"  coalesce(sum({SIGN} * l.taxable) FILTER (WHERE l.cost IS NOT NULL), 0)::bigint AS sales, "
        f"  coalesce(round(sum({SIGN} * l.cost * (l.qty + l.free) / 1000.0)), 0)::bigint AS cost, "
        f"  coalesce(sum({SIGN} * l.taxable) FILTER (WHERE l.cost IS NULL), 0)::bigint AS unknown_cost "
        "FROM document_lines l JOIN documents d ON d.id = l.document_id "
        "JOIN items i ON i.id = l.item_id JOIN stores s ON s.id = d.store_id LEFT JOIN parties p ON p.id = d.party_id "
        "LEFT JOIN beats b ON b.id = p.beat_id LEFT JOIN documents o ON o.id = d.original_id "
        "LEFT JOIN salespeople q ON q.id = coalesce(d.salesperson_id, o.salesperson_id) "
        f"WHERE {SALES} GROUP BY {group} ORDER BY 1", dates(start, end),
    ).fetchall()


@router.get("/api/reports/stock-days")
def stock_days(start: date, end: date, caller: Annotated[Caller, needs("stock.adjustments.view")]):
    """What each item had before a period, what moved in it, and what was there at its end. It
    starts from today's totals and takes off what moved since."""
    rows = caller.db.execute(
        "SELECT i.id, i.name, i.unit, i.pack, i.category, (now.qty - coalesce(m.since, 0) - coalesce(m.moved, 0))::bigint AS before, "
        "  coalesce(m.came, 0)::bigint AS came, coalesce(m.sold, 0)::bigint AS sold, "
        "  coalesce(m.corrected, 0)::bigint AS corrected, "
        "  coalesce(m.moved - m.came - m.sold - m.corrected, 0)::bigint AS other, "
        "  (now.qty - coalesce(m.since, 0))::bigint AS after, "
        "  round((now.qty - coalesce(m.since, 0)) * coalesce((SELECT coalesce(n.avg_cost, n.cost) FROM stock_moves n "
        "    WHERE n.item_id = i.id AND n.at < %(end)s AND coalesce(n.avg_cost, n.cost) IS NOT NULL ORDER BY n.at DESC LIMIT 1), "
        "    i.avg_cost, i.cost) / 1000.0)::bigint AS value "
        "FROM (SELECT item_id, sum(qty) AS qty FROM stock_totals GROUP BY item_id) now JOIN items i ON i.id = now.item_id "
        "LEFT JOIN (SELECT item_id, sum(qty) FILTER (WHERE at >= %(end)s) AS since, coalesce(sum(qty) FILTER (WHERE at < %(end)s), 0) AS moved, "
        "    coalesce(sum(qty) FILTER (WHERE at < %(end)s AND kind IN ('purchase', 'purchase_return', 'receipt', 'receipt_end', 'opening')), 0) AS came, "
        "    coalesce(sum(qty) FILTER (WHERE at < %(end)s AND kind IN ('sale', 'sale_return')), 0) AS sold, "
        "    coalesce(sum(qty) FILTER (WHERE at < %(end)s AND kind = 'adjustment'), 0) AS corrected "
        "  FROM stock_moves WHERE at >= %(start)s GROUP BY item_id) m ON m.item_id = i.id ORDER BY i.name", dates(start, end)).fetchall()
    rows = [row for row in rows if any(row[key] for key in ("before", "came", "sold", "corrected", "other", "after"))]
    if not caller.can("items.cost.view"):
        for row in rows:
            del row["value"]
    return rows


@router.get("/api/reports/losses")
def losses(start: date, end: date, caller: Annotated[Caller, needs("stock.adjustments.view")]):
    """Stock corrections by their reason, which is what stands before a colon in the note."""
    rows = caller.db.execute(
        "SELECT CASE WHEN m.count_id IS NOT NULL THEN 'Stock count' ELSE split_part(m.note, ':', 1) END AS reason, i.name, i.unit, i.pack, "
        "  sum(m.qty)::bigint AS qty, round(sum(m.qty * coalesce(m.avg_cost, m.cost, 0) / 1000.0))::bigint AS value "
        "FROM stock_moves m JOIN items i ON i.id = m.item_id WHERE m.kind = 'adjustment' AND m.at >= %(start)s AND m.at < %(end)s "
        "GROUP BY 1, i.id HAVING sum(m.qty) <> 0 ORDER BY value, i.name", dates(start, end)).fetchall()
    if not caller.can("items.cost.view"):
        for row in rows:
            del row["value"]
    return rows


@router.get("/api/reports/stores")
def store_report(start: date, end: date, caller: Annotated[Caller, needs("reports.books.view")]):
    """What each store earned. Entries that name no store, such as journals, stand by themselves.

    Goods count at their cost when they were sold, so a store's figures do not wait for a stock count.
    """
    period = dates(start, end) | {"late": LATE}
    bought = "d.kind IN ('purchase', 'purchase_return', 'purchase_credit', 'purchase_debit') AND d.at >= %(start)s AND d.at < %(end)s"
    with every_store(caller):
        rows = caller.db.execute(
            "SELECT s.id, s.name, "
            f"  coalesce((SELECT sum({SIGN} * (d.taxable + CASE WHEN d.gst_scheme = 'regular' AND NOT %(late)s = ANY (d.flags) THEN 0 ELSE d.cgst + d.sgst + d.igst END)) "
            f"    FROM documents d WHERE d.store_id = s.id AND {SALES}), 0)::bigint AS sales, "
            f"  coalesce((SELECT round(sum({SIGN} * l.cost * (l.qty + l.free) / 1000.0)) FROM document_lines l "
            f"    JOIN documents d ON d.id = l.document_id WHERE d.store_id = s.id AND {SALES}), 0)::bigint AS cost, "
            f"  (SELECT count(*) FROM document_lines l JOIN documents d ON d.id = l.document_id "
            f"    WHERE d.store_id = s.id AND l.cost IS NULL AND {SALES}) AS unknown_cost, "
            "  coalesce((SELECT round(sum(m.qty * coalesce(m.avg_cost, m.cost, 0) / 1000.0)) FROM stock_moves m WHERE m.store_id = s.id "
            "    AND m.kind = 'adjustment' AND m.at >= %(start)s AND m.at < %(end)s), 0)::bigint "
            # Goods that got lost on the way to this store.
            "  - coalesce((SELECT round(sum((l.qty - g.qty) * coalesce(l.cost, 0) / 1000.0)) FROM transfers t JOIN transfer_receipts r "
            "      ON r.transfer_id = t.id JOIN transfer_receipt_lines g ON g.transfer_id = t.id JOIN transfer_lines l "
            "      ON l.transfer_id = t.id AND l.line = g.line WHERE t.to_store = s.id AND r.at >= %(start)s AND r.at < %(end)s), 0)::bigint "
            "  AS corrections, "
            # What supplier bills cost beyond the goods, less freight that went into stock later.
            "  coalesce((SELECT round(sum(CASE WHEN d.kind IN ('purchase', 'purchase_debit') THEN 1 ELSE -1 END * "
            "      (d.taxable + CASE WHEN d.gst_scheme = 'regular' THEN 0 ELSE d.cgst + d.sgst + d.igst END "
            "       - coalesce((SELECT sum(l.cost * (l.qty + l.free) / 1000.0) FROM document_lines l JOIN items i ON i.id = l.item_id "
            f"          WHERE l.document_id = d.id AND NOT i.is_service), 0)))) FROM documents d WHERE d.store_id = s.id AND {bought}), 0)::bigint "
            "  - coalesce((SELECT sum(c.in_stock) FROM purchase_charges c JOIN documents d ON d.id = c.document_id "
            "      WHERE d.store_id = s.id AND c.at >= %(start)s AND c.at < %(end)s), 0)::bigint AS extra "
            "FROM stores s ORDER BY s.name", period).fetchall()
        spent = caller.db.execute(
            "SELECT coalesce(h.store_id, m.store_id, c.store_id, d.store_id, e.store_id, t.to_store) AS store, x.account, round(sum(x.amount * coalesce(h.part, 1)))::bigint AS amount "
            "FROM postings x LEFT JOIN money_entries m ON m.id = x.ref "
            "LEFT JOIN (SELECT entry_id, store_id, amount / sum(amount) OVER (PARTITION BY entry_id) AS part FROM expense_shares) h "
            "  ON h.entry_id = coalesce(m.reverses, m.id) LEFT JOIN cash_closings c ON c.id = x.ref "
            "LEFT JOIN transfers t ON t.id = x.ref LEFT JOIN documents d ON d.id::text = x.voucher LEFT JOIN payslips p ON p.id = x.ref LEFT JOIN employees e ON e.id = p.employee_id "
            "WHERE x.at >= %(start)s AND x.at < %(end)s GROUP BY 1, 2 HAVING sum(x.amount) <> 0", period).fetchall()
        known = all_accounts(caller)
    others = {"id": None, "name": "", "sales": 0, "cost": 0, "unknown_cost": 0, "corrections": 0, "extra": 0}
    found = {one["id"]: one | {"income": 0, "expenses": []} for one in [*rows, others]}
    for row in spent:
        group = known[row["account"]]["group"]
        if group == "income":
            found[row["store"]]["income"] -= row["amount"]
        elif group == "expense":
            found[row["store"]]["expenses"].append({"name": known[row["account"]]["name"], "amount": row["amount"]})
    for one in found.values():
        one["profit"] = (one["sales"] - one["cost"] - one["extra"] + one["corrections"] + one["income"]
                         - sum(each["amount"] for each in one["expenses"]))
    return [one for one in found.values() if one["id"] or one["income"] or one["expenses"]]


@router.get("/api/reports/gst")
def gst_report(start: date, end: date, caller: Annotated[Caller, needs("reports.gst.view")], gstin: str | None = None):
    """The figures an accountant needs for GSTR-1 and GSTR-3B, laid out in that order.

    Purchases are counted by the date on the supplier's bill, or by the day they
    were entered when that month was already locked. Returns are filed for the
    whole GSTIN, so this covers every store that has it, whichever one is chosen.
    """
    own = chosen(caller, gstin)
    with every_store(caller):
        return gst_figures(caller, start, end, own) | {"gstins": registrations(caller), "gstin": own and own["gstin"]}


def gst_figures(caller: Caller, start: date, end: date, own: dict | None) -> dict:
    """own is one GSTIN of several, from app/registrations.py."""
    period = dates(start, end) | {"large": LARGE_B2C, "first": start, "last": end, "late": LATE,
                                  "own": own and own["gstin"], "stores": own and own["stores"]}
    here = "(%(own)s::text IS NULL OR {}.store_id = ANY(%(stores)s::uuid[]))".format
    sums = ", ".join(
        f"sum({SIGN} * l.{part})::bigint AS {part}" for part in ("taxable", "cgst", "sgst", "igst")
    )
    plain = ", ".join(f"sum(l.{part})::bigint AS {part}" for part in
                      ("taxable", "cgst", "sgst", "igst"))
    # A credit note made too late changes the dues but not the tax.
    sales = f"{SALES} AND {here('d')}"
    counted = f"{sales} AND NOT %(late)s = ANY (d.flags)"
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
    figures = {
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
        # Goods without GST, by the reason and by who bought them.
        "zero": caller.db.execute(
            f"SELECT d.place, {buyer} AS buyer, i.no_gst, sum({SIGN} * l.taxable)::bigint AS taxable {joined} "
            f"JOIN items i ON i.id = l.item_id WHERE {counted} AND l.gst_bp = 0 GROUP BY 1, 2, 3 ORDER BY 1, 2, 3", period,
        ).fetchall(),
        "late": caller.db.execute(
            f"SELECT count(*) AS count, coalesce(sum(d.total), 0)::bigint AS total "
            f"FROM documents d WHERE {sales} AND %(late)s = ANY (d.flags)", period,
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
            f"FROM documents d WHERE {sales} "
            "GROUP BY split_part(d.number, '/', 1), split_part(d.number, '/', 2) "
            "ORDER BY 1, 3", period,
        ).fetchall() + caller.db.execute(
            # Invoices that the shop made to itself. A cancelled expense keeps its number.
            "SELECT 'self' AS kind, split_part(t.own_number, '/', 1) AS series, min(t.own_number) AS first, max(t.own_number) AS last, "
            f"  count(*) FILTER (WHERE {NOT_CANCELLED}) AS count, count(*) FILTER (WHERE NOT {NOT_CANCELLED}) AS missing "
            "FROM expense_taxes t JOIN money_entries m ON m.id = t.entry_id WHERE t.own_number <> '' "
            f"AND t.tax_day BETWEEN %(first)s AND %(last)s AND {here('m')} GROUP BY 2, split_part(t.own_number, '/', 2) ORDER BY 3", period,
        ).fetchall(),
        "purchases": caller.db.execute(
            f"SELECT l.gst_bp, {sums} {joined} WHERE {here('d')} AND ("
            "  (d.kind = 'purchase' AND coalesce(d.tax_day, d.supplier_date) BETWEEN %(first)s AND %(last)s) OR "
            "  (d.kind LIKE 'purchase_%%' AND d.at >= %(start)s AND d.at < %(end)s)) "
            "GROUP BY l.gst_bp ORDER BY l.gst_bp", period,
        ).fetchall(),
        "expenses": caller.db.execute(
            "SELECT t.gst_bp, t.reverse, t.claimed, sum(t.taxable)::bigint AS taxable, sum(t.cgst)::bigint AS cgst, "
            "  sum(t.sgst)::bigint AS sgst, sum(t.igst)::bigint AS igst "
            "FROM expense_taxes t JOIN money_entries m ON m.id = t.entry_id "
            f"WHERE t.tax_day BETWEEN %(first)s AND %(last)s AND {NOT_CANCELLED} AND {here('m')} "
            "GROUP BY t.reverse, t.claimed, t.gst_bp ORDER BY t.reverse, t.gst_bp", period,
        ).fetchall(),
    }
    return add_transfers(caller, figures, period) if own else figures


def add_transfers(caller: Caller, figures: dict, period: dict) -> dict:
    """Goods for a store with another GSTIN are a sale there, and what came from one is a purchase."""
    sent = caller.db.execute(
        "SELECT t.id, t.number, t.at, o.name AS party_name, t.to_gstin AS party_gstin, left(t.to_gstin, 2) AS place, w.total, "
        "  NULL AS original_number, l.gst_bp, sum(l.taxable)::bigint AS taxable, sum(l.cgst)::bigint AS cgst, "
        "  sum(l.sgst)::bigint AS sgst, sum(l.igst)::bigint AS igst "
        f"FROM transfers t JOIN stores o ON o.id = t.to_store JOIN transfer_lines l ON l.transfer_id = t.id {TRANSFER_TOTAL} "
        f"WHERE t.gstin = %(own)s AND t.at >= %(start)s AND t.at < %(end)s AND {KEPT_TRANSFER} "
        "GROUP BY t.id, o.name, w.total, l.gst_bp ORDER BY t.at, t.number, l.gst_bp", period).fetchall()
    figures["b2b"] += [{key: value for key, value in row.items() if key != "id"} for row in sent]
    lines = caller.db.execute(
        "SELECT 'B2B' AS buyer, l.hsn, l.unit, l.gst_bp, sum(l.qty)::bigint AS qty, sum(l.taxable)::bigint AS taxable, "
        "  sum(l.cgst)::bigint AS cgst, sum(l.sgst)::bigint AS sgst, sum(l.igst)::bigint AS igst "
        "FROM transfer_lines l JOIN transfers t ON t.id = l.transfer_id "
        f"WHERE t.gstin = %(own)s AND t.at >= %(start)s AND t.at < %(end)s AND {KEPT_TRANSFER} "
        "GROUP BY l.hsn, l.unit, l.gst_bp ORDER BY l.hsn, l.gst_bp", period).fetchall()
    merge(figures["hsn"], lines, "buyer", "hsn", "unit", "gst_bp")
    figures["zero"] += caller.db.execute(
        "SELECT left(t.to_gstin, 2) AS place, 'B2B' AS buyer, i.no_gst, sum(l.taxable)::bigint AS taxable "
        "FROM transfer_lines l JOIN transfers t ON t.id = l.transfer_id JOIN items i ON i.id = l.item_id "
        f"WHERE t.gstin = %(own)s AND t.at >= %(start)s AND t.at < %(end)s AND l.gst_bp = 0 AND {KEPT_TRANSFER} "
        "GROUP BY 1, 3", period).fetchall()
    figures["documents"] += caller.db.execute(
        "SELECT 'transfer' AS kind, split_part(t.number, '/', 1) AS series, min(t.number) AS first, max(t.number) AS last, "
        f"  count(*) FILTER (WHERE {KEPT_TRANSFER}) AS count, count(*) FILTER (WHERE NOT {KEPT_TRANSFER}) AS missing "
        "FROM transfers t WHERE t.gstin = %(own)s AND t.at >= %(start)s AND t.at < %(end)s "
        "GROUP BY 2, split_part(t.number, '/', 2) ORDER BY 3", period).fetchall()
    merge(figures["purchases"], caller.db.execute(
        "SELECT c.gst_bp, sum(c.taxable)::bigint AS taxable, sum(c.cgst)::bigint AS cgst, sum(c.sgst)::bigint AS sgst, sum(c.igst)::bigint AS igst "
        "FROM transfer_credit c JOIN transfers t ON t.id = c.transfer_id JOIN transfer_receipts r ON r.transfer_id = t.id "
        "WHERE t.to_gstin = %(own)s AND r.at >= %(start)s AND r.at < %(end)s GROUP BY c.gst_bp", period).fetchall(), "gst_bp")
    figures["purchases"].sort(key=lambda row: row["gst_bp"])
    return figures


def merge(rows: list[dict], more: list[dict], *same: str) -> None:
    """Add the sums of rows that belong together."""
    known = {tuple(row[key] for key in same): row for row in rows}
    for one in more:
        found = known.get(tuple(one[key] for key in same))
        if not found:
            rows.append(one)
            continue
        for key, value in one.items():
            if key not in same:
                found[key] += value
