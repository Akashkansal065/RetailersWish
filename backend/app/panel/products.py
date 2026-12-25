"""The list of packed goods that all shops share. See app/products.py."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool

from app.moving import ITEM_NAMES, MAX_XML, guess, item_row, table
from app.panel.core import Member, needs
from app.products import printed
from app.sheets import read_file

router = APIRouter()

See = Annotated[Member, needs("service.products.view")]
Edit = Annotated[Member, needs("service.products.edit")]
MOST = 200_000
FIELDS = {field: ITEM_NAMES[field] for field in ("name", "barcode", "unit", "hsn", "gst_bp", "mrp", "brand")}


@router.get("/api/products")
def products(member: See, search: Annotated[str, Query(max_length=100)] = ""):
    return {
        "count": member.db.execute("SELECT count(*) AS n FROM products").fetchone()["n"],
        "rows": member.db.execute(
            "SELECT * FROM products WHERE strpos(lower(name), lower(%(s)s)) > 0 OR strpos(barcode, %(s)s) > 0 "
            "ORDER BY changed_at DESC, name LIMIT 300", {"s": search.strip()}).fetchall(),
    }


@router.post("/api/products/import")
async def bring(request: Request, member: Edit, save: bool = False):
    """Rows without a name or a printed barcode are left out, because such lists always have some."""
    data = await read_file(request, MAX_XML)
    return await run_in_threadpool(read, member, data, save)


def read(member: Member, data: bytes, save: bool) -> dict:
    _, titles, rows = table(data, FIELDS, MOST)
    fields = guess(titles, FIELDS)
    if not {"name", "barcode"}.issubset(fields):
        raise HTTPException(422, "The file needs a column with the barcode and one with the name")
    found, out = {}, 0
    for row in rows:
        one = item_row({field: value for field, value in zip(fields, row, strict=False) if field}, False)
        if not one:
            continue
        gst = round(float(one["gst_bp"]) * 100) if "gst_bp" in one else None
        mrp = round(float(one["mrp"]) * 100) if "mrp" in one else None
        if not printed(one.get("barcode", "")) or (gst or 0) > 10_000 or (mrp or 0) > 10**11:
            out += 1
            continue
        found[one["barcode"]] = (one["barcode"], one["name"], one.get("brand", "")[:60], one.get("unit", "PCS"), one.get("hsn", ""), gst, mrp)
    if save:
        with member.db.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO products (barcode, name, brand, unit, hsn, gst_bp, mrp, source) VALUES (%s, %s, %s, %s, %s, %s, %s, 'team') "
                "ON CONFLICT (barcode) DO UPDATE SET name = excluded.name, brand = excluded.brand, unit = excluded.unit, hsn = excluded.hsn, "
                "  gst_bp = excluded.gst_bp, mrp = excluded.mrp, source = 'team', changed_at = now()", list(found.values()))
    member.log("Added to the product list" if save else "Checked a product list", products=len(found))
    return {"good": len(found), "left_out": out, "saved": save}


@router.delete("/api/products/{barcode}", status_code=204)
def drop(barcode: str, member: Edit):
    if not member.db.execute("DELETE FROM products WHERE barcode = %s", (barcode,)).rowcount:
        raise HTTPException(404, "Not found")
    member.log("Took a product off the list", barcode=barcode)
