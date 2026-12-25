"""Packed goods by the barcode of their maker, shared by all shops, so that a scan fills in a new item.

The service's team uploads lists in the panel. Every night the list also learns from the shops: what is printed
on a pack, once three shops have it and two of them call it the same. Never a price, a cost or a shop."""

from typing import Annotated

import psycopg
from fastapi import APIRouter, Path

from app.core import Caller, needs

router = APIRouter()

SHOPS = 3  # that need to have a barcode before others see it


def printed(code: str) -> bool:
    """A barcode of the maker, with a right last digit. Codes that begin with 2 are a shop's own."""
    if not code.isascii() or not code.isdigit() or len(code) not in (8, 12, 13, 14) or (len(code) == 13 and code[0] == "2"):
        return False
    digits = [int(one) for one in reversed(code)]
    return (sum(digits[::2]) + 3 * sum(digits[1::2])) % 10 == 0 and any(digits)


@router.get("/api/products/{barcode}")
def product(barcode: Annotated[str, Path(max_length=60)], caller: Annotated[Caller, needs("items.list.edit")]):
    """Null when nobody knows it, which is no mistake."""
    return caller.db.execute("SELECT name, brand, unit, hsn, gst_bp, mrp FROM products WHERE barcode = %s", (barcode,)).fetchone()


def learn(url: str) -> int:
    with psycopg.connect(url, autocommit=True) as db:
        rows = db.execute(
            "WITH own AS (SELECT i.barcode, i.business_id, i.name, i.unit, i.hsn, i.mrp, CASE WHEN b.gst_scheme = 'regular' THEN i.gst_bp END AS gst_bp "
            "  FROM items i JOIN businesses b ON b.id = i.business_id WHERE b.share_products AND i.active AND i.barcode ~ '^[0-9]{8,14}$'), "
            "names AS (SELECT barcode, mode() WITHIN GROUP (ORDER BY name) AS name, count(DISTINCT business_id) AS n FROM own "
            "  GROUP BY barcode, lower(regexp_replace(name, '[^[:alnum:]]', '', 'g'))), "
            "best AS (SELECT DISTINCT ON (barcode) barcode, name FROM names WHERE n >= 2 ORDER BY barcode, n DESC, name) "
            "SELECT o.barcode, b.name, mode() WITHIN GROUP (ORDER BY o.unit) AS unit, "
            "  coalesce(mode() WITHIN GROUP (ORDER BY o.hsn) FILTER (WHERE o.hsn <> ''), '') AS hsn, "
            "  mode() WITHIN GROUP (ORDER BY o.gst_bp) FILTER (WHERE o.gst_bp IS NOT NULL) AS gst_bp, "
            "  mode() WITHIN GROUP (ORDER BY o.mrp) FILTER (WHERE o.mrp IS NOT NULL) AS mrp "
            "FROM own o JOIN best b ON b.barcode = o.barcode GROUP BY o.barcode, b.name HAVING count(DISTINCT o.business_id) >= %s", (SHOPS,)).fetchall()
        with db.transaction(), db.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO products (barcode, name, unit, hsn, gst_bp, mrp, source) VALUES (%s, %s, %s, %s, %s, %s, 'shops') "
                "ON CONFLICT (barcode) DO UPDATE SET name = excluded.name, unit = excluded.unit, hsn = excluded.hsn, gst_bp = excluded.gst_bp, "
                "  mrp = excluded.mrp, changed_at = now() WHERE products.source = 'shops'", [row for row in rows if printed(row[0])])
    return len(rows)
