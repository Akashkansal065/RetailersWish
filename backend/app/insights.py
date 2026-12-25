"""Figures that help the owner decide: how sales develop, goods that do not sell, and what
each supplier charges. Also the working sheets for GSTR-3B and CMP-08."""

from datetime import date, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query

from app.core import Caller, between, day_start, every_store, needs, today
from app.documents import SALE_KINDS
from app.reports import DAY, SALES, SIGN, dates, gst_figures

router = APIRouter()

TAXES = ("cgst", "sgst", "igst")


def net_sales(caller: Caller, start: date, end: date) -> int:
    return caller.db.execute(
        f"SELECT coalesce(sum({SIGN} * d.total), 0)::bigint AS n FROM documents d WHERE {SALES}", dates(start, end)
    ).fetchone()["n"]


def year_before(day: date) -> date:
    return day.replace(year=day.year - 1, day=28 if (day.month, day.day) == (2, 29) else day.day)


def month_before(day: date) -> date:
    last = day.replace(day=1) - timedelta(days=1)
    return last.replace(day=min(day.day, last.day))


@router.get("/api/reports/trend")
def trend(caller: Annotated[Caller, needs("reports.sales.view")]):
    """Sales of the last 30 days and 12 months, and this month next to the same days before."""
    now = today()
    first = now.replace(day=1)
    days = caller.db.execute(
        f"SELECT x::date AS day, coalesce(sum({SIGN} * d.total), 0)::bigint AS total "
        "FROM generate_series(%(first)s::date, %(last)s::date, interval '1 day') x "
        f"LEFT JOIN documents d ON {DAY} = x::date AND d.at >= %(since)s AND d.kind IN {SALE_KINDS} "
        "GROUP BY x ORDER BY x",
        {"first": now - timedelta(days=29), "last": now, "since": day_start(now - timedelta(days=29))},
    ).fetchall()
    since = year_before(first) + timedelta(days=31)
    months = caller.db.execute(
        f"SELECT x::date AS day, coalesce(sum({SIGN} * d.total), 0)::bigint AS total "
        "FROM generate_series(%(first)s::date, %(last)s::date, interval '1 month') x "
        f"LEFT JOIN documents d ON date_trunc('month', {DAY}) = x AND d.at >= %(since)s AND d.kind IN {SALE_KINDS} "
        "GROUP BY x ORDER BY x",
        {"first": since.replace(day=1), "last": first, "since": day_start(since.replace(day=1))},
    ).fetchall()
    earlier, last_year = month_before(now), year_before(now)
    best = caller.db.execute(
        f"SELECT i.name AS label, sum({SIGN} * l.total)::bigint AS total FROM document_lines l "
        f"JOIN documents d ON d.id = l.document_id JOIN items i ON i.id = l.item_id WHERE {SALES} "
        "GROUP BY i.id ORDER BY 2 DESC LIMIT 5", dates(first, now),
    ).fetchall()
    return {
        "days": days, "months": months, "best": best,
        "this_month": net_sales(caller, first, now),
        "last_month": net_sales(caller, earlier.replace(day=1), earlier),
        "last_year": net_sales(caller, last_year.replace(day=1), last_year),
    }


@router.get("/api/reports/slow-stock")
def slow_stock(
    caller: Annotated[Caller, needs("stock.adjustments.view")], days: Annotated[int, Query(ge=1, le=730)] = 60,
):
    """Goods in stock that nobody bought for this long. New goods get as long to sell."""
    rows = caller.db.execute(
        "SELECT i.id, i.name, i.unit, i.category, i.brand, i.pack, q.qty, s.at AS last_sold, m.first_in, "
        "  round(q.qty * coalesce(i.avg_cost, i.cost) / 1000.0)::bigint AS value "
        "FROM (SELECT item_id, sum(qty)::bigint AS qty FROM stock_totals GROUP BY item_id HAVING sum(qty) > 0) q "
        "JOIN items i ON i.id = q.item_id AND NOT i.is_service "
        "JOIN LATERAL (SELECT min(at) AS first_in FROM stock_moves WHERE item_id = i.id AND qty > 0) m ON true "
        "LEFT JOIN LATERAL (SELECT max(at) AS at FROM stock_moves WHERE item_id = i.id "
        "  AND (kind = 'sale' OR (kind IN ('made', 'repack') AND qty < 0))) s ON true "
        "WHERE coalesce(s.at, m.first_in) < %s ORDER BY value DESC NULLS LAST, i.name",
        (day_start(today() - timedelta(days=days)),),
    ).fetchall()
    if not caller.can("items.cost.view"):
        for row in rows:
            del row["value"]
    return rows


@router.get("/api/reports/supplier-prices")
def supplier_prices(
    caller: Annotated[Caller, needs("items.cost.view")], item_id: UUID | None = None,
):
    """For each item the last price of every supplier, cheapest first. With an item, every
    purchase of it. Prices count discounts and free goods, before tax."""
    price = "round(l.taxable * 1000.0 / (l.qty + l.free))::bigint"
    joined = (
        "FROM document_lines l JOIN documents d ON d.id = l.document_id AND d.kind = 'purchase' "
        "JOIN items i ON i.id = l.item_id WHERE l.qty > 0 "
    )
    with every_store(caller):
        if item_id:
            return caller.db.execute(
                f"SELECT d.id, d.number, d.supplier_date AS day, d.party_name AS supplier, l.qty, l.free, l.unit, "
                f"  {price} AS price {joined} AND i.id = %s ORDER BY d.supplier_date DESC, d.at DESC LIMIT 200",
                (item_id,),
            ).fetchall()
        rows = caller.db.execute(
            f"SELECT DISTINCT ON (i.id, d.party_id) i.id AS item_id, i.name, i.unit, d.party_name AS supplier, "
            f"  {price} AS price, d.supplier_date AS day {joined} AND i.active "
            "ORDER BY i.id, d.party_id, d.supplier_date DESC, d.at DESC"
        ).fetchall()
    found: dict[UUID, dict] = {}
    for row in rows:
        one = found.setdefault(row["item_id"], {
            "item_id": row["item_id"], "name": row["name"], "unit": row["unit"], "suppliers": []})
        one["suppliers"].append({key: row[key] for key in ("supplier", "price", "day")})
    for one in found.values():
        one["suppliers"].sort(key=lambda each: (each["price"], each["supplier"].lower()))
        one["last"] = max(one["suppliers"], key=lambda each: each["day"])
    return sorted(found.values(), key=lambda one: one["name"].lower())


# ---- Working sheets for the GST returns ----


def add(*parts: dict) -> dict:
    return {key: sum(one[key] for one in parts) for key in ("taxable", *TAXES)}


def signed(row: dict, sign: int = 1) -> dict:
    return {key: sign * row[key] for key in ("taxable", *TAXES)}


@router.get("/api/reports/gstr3b")
def gstr3b(start: date, end: date, caller: Annotated[Caller, needs("reports.gst.view")]):
    """GSTR-3B by its own table numbers. Only a worksheet: the portal's figures decide."""
    if caller.db.execute("SELECT gst_scheme FROM businesses").fetchone()["gst_scheme"] != "regular":
        raise HTTPException(409, "GSTR-3B is for a shop under the regular GST scheme")
    with every_store(caller):
        figures = gst_figures(caller, start, end)
        state = caller.db.execute("SELECT state_code FROM businesses").fetchone()["state_code"]
    signs = {"b2b": 1, "b2b_debits": 1, "b2b_returns": -1, "b2c_large": 1, "b2c_large_debits": 1,
             "b2c_large_returns": -1, "b2c": 1}
    out = [(row, signed(row, sign)) for part, sign in signs.items() for row in figures[part]]
    places: dict[str, dict] = {}
    for part, sign in signs.items():
        for row in figures[part]:
            if part.startswith("b2c") and row["igst"] and row["place"] != state:
                places[row["place"]] = add(places.get(row["place"], add()), signed(row, sign))
    reverse = [row for row in figures["expenses"] if row["reverse"]]
    claimed = [row for row in figures["expenses"] if row["claimed"]]
    outward = add(*(sums for row, sums in out if row["gst_bp"]))
    owed = add(*map(signed, reverse))
    credit = {
        "reverse": add(*(signed(row) for row in claimed if row["reverse"])),
        "other": add(*(signed(row) for row in figures["purchases"] if row["gst_bp"]),
                     *(signed(row) for row in claimed if not row["reverse"])),
    }
    return {
        "outward": outward, "without_gst": add(*(sums for row, sums in out if not row["gst_bp"]))["taxable"],
        "reverse": owed, "to_other_states": [{"place": place, **sums} for place, sums in sorted(places.items())],
        "credit": credit, "to_pay": settle(outward, owed, add(*credit.values())),
    }


def settle(outward: dict, reverse: dict, credit: dict) -> dict:
    """What is left to pay in cash. IGST credit goes first, then each tax pays its own, and
    CGST never pays SGST. Credit from earlier months is not known here."""
    owed = {tax: max(outward[tax], 0) for tax in TAXES}
    left = {tax: max(credit[tax], 0) + max(-outward[tax], 0) for tax in TAXES}

    def use(source: str, target: str) -> None:
        amount = min(left[source], owed[target])
        left[source] -= amount
        owed[target] -= amount

    for source, target in (("igst", "igst"), ("igst", "cgst"), ("igst", "sgst"), ("cgst", "cgst"),
                           ("sgst", "sgst"), ("cgst", "igst"), ("sgst", "igst")):
        use(source, target)
    # Reverse charge can only be paid in cash.
    return {"cash": {tax: owed[tax] + reverse[tax] for tax in TAXES}, "credit_left": left}


@router.get("/api/reports/cmp08")
def cmp08(
    start: date, end: date, caller: Annotated[Caller, needs("reports.gst.view")],
    rate_bp: Annotated[int, Query(ge=0, le=1000)] = 100, without_exempt: bool = False,
):
    """The quarterly statement of a composition shop. Traders pay 1%, half CGST and half SGST, and
    not on exempt goods (rule 7 of the CGST Rules, as changed from 1 January 2018). Many such shops
    never enter the GST rates of their goods, so leaving out what has none is their choice."""
    if caller.db.execute("SELECT gst_scheme FROM businesses").fetchone()["gst_scheme"] != "composition":
        raise HTTPException(409, "CMP-08 is for a shop under the composition scheme")
    first, last = between(start, end)
    with every_store(caller):
        found = caller.db.execute(
            f"SELECT coalesce(sum({SIGN} * l.total), 0)::bigint AS sales, "
            f"  coalesce(sum({SIGN} * l.total) FILTER (WHERE i.gst_bp > 0), 0)::bigint AS taxed "
            "FROM documents d JOIN document_lines l ON l.document_id = d.id JOIN items i ON i.id = l.item_id "
            f"WHERE d.kind IN {SALE_KINDS} AND d.at >= %s AND d.at < %s", (first, last),
        ).fetchone()
        reverse = add(*(signed(row) for row in gst_figures(caller, start, end)["expenses"] if row["reverse"]))
    half = max(found["taxed" if without_exempt else "sales"], 0) * rate_bp // 20000
    return {**found, "cgst": half, "sgst": half, "reverse": reverse,
            "to_pay": 2 * half + sum(reverse[tax] for tax in TAXES)}
