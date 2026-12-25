"""Supplier bills that nobody has to type: from the Excel or CSV file that the supplier's software
writes. What was read here, or from a photo by the assistant, only fills in the form."""

import re
from calendar import monthrange
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from app.core import Caller, needs, today
from app.sheets import read_file, read_rows

router = APIRouter()


class ReadLine(BaseModel):
    name: str
    hsn: str | None
    qty: float
    free_qty: float | None
    rate_before_tax: float
    discount_amount: float | None
    gst_percent: float | None
    mrp: float | None
    batch: str | None
    expires: str | None


class ReadBill(BaseModel):
    is_a_bill: bool
    supplier_name: str | None
    supplier_gstin: str | None
    number: str | None
    day: str | None
    igst: bool
    lines: list[ReadLine]
    total: float | None
    unsure: list[str]


class FileLine(ReadLine):
    barcode: str = ""
    their_item: UUID | None = None  # in the shop of a supplier who uses this app
    serials: list[str] = []


def scaled(value: float | None, by: int) -> int | None:
    if value is None or not 0 <= value < 10**9:
        return None
    return round(Decimal(str(value)) * by)


def as_date(text: str | None) -> date | None:
    try:
        return date.fromisoformat(text or "")
    except ValueError:
        return None


def simple(name: str) -> str:
    return "".join(filter(str.isalnum, name.lower()))


def match_items(caller: Caller, supplier: UUID | None, lines: list[ReadLine]) -> list[UUID | None]:
    """The shop's item for each line: the one that a person chose for it before, by barcode, by the
    same name, or by a name that is close enough. Anything less sure is left to the person."""
    learned = {row["called"]: row["item_id"] for row in caller.db.execute(
        "SELECT s.called, s.item_id FROM supplier_items s JOIN items i ON i.id = s.item_id WHERE s.supplier_id = %s AND i.active", (supplier,))}
    barcodes = {row["barcode"]: row["id"] for row in caller.db.execute(
        "SELECT barcode, id FROM items WHERE active AND barcode IS NOT NULL UNION ALL "
        "SELECT b.code, b.item_id FROM item_barcodes b JOIN items i ON i.id = b.item_id WHERE i.active AND b.qty = 1000")}
    items = caller.db.execute("SELECT id, name, hsn FROM items WHERE active AND NOT is_service").fetchall()
    by_name = {simple(one["name"]): one["id"] for one in items}
    before = {row["item_id"] for row in caller.db.execute(
        "SELECT DISTINCT l.item_id FROM document_lines l JOIN documents d ON d.id = l.document_id "
        "WHERE d.kind = 'purchase' AND d.party_id = %s", (supplier,))} if supplier else set()

    def words(name: str) -> set[str]:
        return {"".join(filter(str.isalnum, word)) for word in name.lower().split()} - {""}

    known = [(one["id"], words(one["name"])) for one in items]
    found = []
    for line in lines:
        exact = learned.get(simple(line.name)) or barcodes.get(getattr(line, "barcode", "")) or by_name.get(simple(line.name))
        if not exact:
            mine = words(line.name)
            close = [
                item for item, other in known
                if mine and other and len(mine & other) / len(mine | other) >= (0.6 if item in before else 0.8)
            ]
            exact = close[0] if len(close) == 1 else None
        found.append(exact)
    return found


def fill_in(caller: Caller, bill: ReadBill, known: dict | None = None) -> dict:
    """known is the supplier, when it is clear whose bill this is."""
    gstin = (bill.supplier_gstin or "").upper().replace(" ", "")
    supplier = known and {key: known[key] for key in ("id", "name", "gstin")} or caller.db.execute(
        "SELECT id, name, gstin FROM parties WHERE kind = 'supplier' AND active AND (gstin = %s OR lower(name) = lower(%s)) "
        "ORDER BY gstin IS DISTINCT FROM %s LIMIT 1", (gstin, bill.supplier_name or "", gstin)).fetchone()
    items = match_items(caller, supplier and supplier["id"], bill.lines)
    day = as_date(bill.day)
    lines = [
        {
            "item_id": item, "name": line.name[:120], "hsn": "".join(filter(str.isdigit, line.hsn or ""))[:8],
            "qty": scaled(line.qty, 1000), "free": scaled(line.free_qty, 1000), "price": scaled(line.rate_before_tax, 100),
            "discount": scaled(line.discount_amount, 100), "gst_bp": min(scaled(line.gst_percent, 100) or 0, 10000),
            "mrp": scaled(line.mrp, 100), "batch": (line.batch or "")[:60], "expires": as_date(line.expires),
            "their_item": getattr(line, "their_item", None), "serials": getattr(line, "serials", []),
        } for line, item in zip(bill.lines, items, strict=True)
    ]
    return {
        "supplier": supplier, "supplier_name": (bill.supplier_name or "")[:120], "supplier_gstin": gstin[:15],
        "number": (bill.number or "")[:60], "day": day if day and day <= today() else None, "interstate": bill.igst,
        "total": scaled(bill.total, 100), "lines": lines, "unsure": [one[:300] for one in bill.unsure[:10]],
    }


# ---- Files ----

# What software calls the columns, in small letters without spaces and signs. The first match wins.
COLUMNS = {
    "name": "itemname productname itemdescription productdescription descriptionofgoods description particulars medicinename nameofitem nameofproduct goods item product",
    "barcode": "barcode ean eancode upc",
    "hsn": "hsncode hsnsac hsnsaccode hsn",
    "qty": "billedqty saleqty quantity qty billqty pcs",
    "free": "freeqty freequantity free schemeqty scheme",
    "rate": "ratebeforetax ratebeforegst pricebeforetax basicrate saleprice unitprice unitrate price rate ptr",
    "off_percent": "discount% disc% cd% discountpercent discpercent discper",
    "off": "discountamount discountamt discamt discount disc",
    "gst": "gst% gstrate tax% taxrate gstpercent gstper taxpercent igst% igstrate gst",
    "cgst": "cgst% cgstrate cgstpercent cgstper",
    "sgst": "sgst% sgstrate sgstpercent sgstper",
    "igst_amount": "igstamount igstamt igst",
    "mrp": "mrp",
    "batch": "batchno batchnumber batch lotno",
    "expires": "expirydate expiry expdate exp",
    "number": "invoiceno invoicenumber invno billno billnumber vchno voucherno",
    "day": "invoicedate billdate invdate vchdate voucherdate date",
    "gstin": "suppliergstin sellergstin gstin gstinno gstno",
    "supplier": "suppliername sellername supplier seller",
    "total": "billamount billtotal invoiceamount invoicetotal invoicevalue grandtotal",
}
RATES = {0, 0.1, 0.25, 1, 1.5, 3, 5, 6, 7.5, 12, 18, 28, 40}
FIELD = {}
for _field, _names in COLUMNS.items():
    for _name in _names.split():
        FIELD.setdefault(_name, _field)
MONTHS = {name: place for place, name in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}


def field_of(title: object) -> str | None:
    text = "".join(sign for sign in str(title or "").lower() if sign.isalnum() or sign == "%")
    return FIELD.get(text) or FIELD.get(text.replace("%", "")) if text else None


def number(value: object) -> float | None:
    text = re.sub(r"[^0-9.\-]", "", str(value if value is not None else ""))
    try:
        return float(Decimal(text)) if text else None
    except InvalidOperation:
        return None


def words(value: object) -> str:
    if isinstance(value, float) and value.is_integer():
        value = int(value)  # Excel keeps codes as numbers.
    return str(value if value is not None else "").strip()


def day_of(value: object, last: bool = False) -> str | None:
    """A date as YYYY-MM-DD. Indian files write the day first. last is for an expiry: a month alone, such
    as 03/27 or Mar-27, means its last day."""
    if isinstance(value, datetime | date):
        return f"{value:%Y-%m-%d}"
    text = words(value).lower()
    if re.match(r"\d{4}-\d\d-\d\d", text):
        text = text[:10]  # without the time
    parts = [str(MONTHS.get(one[:3], one)) for one in re.findall(r"\d+|[a-z]+", text)]
    if not all(one.isdigit() for one in parts):
        return None
    numbers = [int(one) for one in parts[:3]]
    if len(numbers) == 2 and last:
        numbers = [0, *numbers]
    if len(numbers) != 3:
        return None
    if numbers[0] > 31:
        numbers.reverse()
    when, month, year = numbers
    year += 2000 if year < 100 else 0
    try:
        return date(year, month, when or monthrange(year, month)[1]).isoformat()
    except ValueError:
        return None


def bill_of(rows: list[tuple]) -> ReadBill:
    """The bill in a file with one line for each item. The titles may come after a few lines about the bill."""
    titles = next((
        (place, found) for place, row in enumerate(rows[:40])
        if {"name", "qty", "rate"} <= set(found := [field_of(one) for one in row])), None)
    if not titles:
        raise HTTPException(422, "The file needs a line of titles with at least the item, the quantity and the rate")
    start, fields = titles
    about: dict[str, object] = {}
    for row in rows[:start]:  # Such as "Invoice No: 123", in one cell or in two.
        cells = [one for one in row if words(one)]
        for place, one in enumerate(cells):
            title, _, value = str(one).partition(":")
            field = field_of(title)
            value = value.strip() or (cells[place + 1] if place + 1 < len(cells) else "")
            if field in ("number", "day", "gstin", "supplier", "total") and words(value):
                about.setdefault(field, value)
    lines, numbers = [], []
    for row in rows[start + 1:]:
        one: dict[str, object] = {}
        for field, value in zip(fields, row, strict=False):
            if field and words(value) and field not in one:
                one[field] = value
        for field in ("number", "day", "gstin", "supplier", "total"):
            if field in one:
                about[field] = one[field]
        qty, free = number(one.get("qty")) or 0, number(one.get("free")) or 0
        if not words(one.get("name")) or qty + free <= 0 or "rate" not in one and qty:
            continue  # An empty line or the totals at the end.
        if "number" in one and words(one["number"]) not in numbers:
            numbers.append(words(one["number"]))
        rate = number(one.get("rate")) or 0
        off = number(one.get("off")) or 0
        if percent := number(one.get("off_percent")):
            off = float(round(Decimal(str(rate)) * Decimal(str(qty)) * Decimal(str(percent)) / 100, 2))
        halves = [number(one.get(half)) for half in ("cgst", "sgst")]
        gst = number(one.get("gst")) if "gst" in one else sum(halves) if None not in halves else None
        if gst and gst < 0.5 and gst != 0.25:
            gst = round(gst * 100, 2)  # Excel keeps 18% as 0.18.
        if gst not in RATES:  # Such as a column with the amount of GST.
            gst = None
        lines.append(FileLine(
            name=words(one["name"])[:120], hsn=words(one.get("hsn")) or None, qty=qty or free, free_qty=free if qty else None,
            rate_before_tax=rate if qty else 0, discount_amount=off or None,
            gst_percent=gst, mrp=number(one.get("mrp")),
            batch=words(one.get("batch")) or None, expires=day_of(one.get("expires"), last=True), barcode=words(one.get("barcode"))[:60]))
        if number(one.get("igst_amount")):
            about["igst"] = True
    if len(numbers) > 1:
        raise HTTPException(422, f"This file has {len(numbers)} bills. Save each bill in a file of its own.")
    if not lines:
        raise HTTPException(422, "The file has no lines with an item, a quantity and a rate")
    if len(lines) > 1000:
        raise HTTPException(422, "The file has more than 1,000 lines. Is it one bill?")
    unsure = ["The rates of the file were taken as rates before GST."]
    if any(one.gst_percent is None for one in lines):
        unsure.append("Some lines have no GST rate in the file. The rate of the item is not filled in, so check them.")
    left_out = [words(title) for title, field in zip(rows[start], fields, strict=True) if words(title) and not field]
    if left_out:
        unsure.append(f"Not used from the file: {', '.join(left_out)[:200]}")
    return ReadBill(
        is_a_bill=True, supplier_name=words(about.get("supplier")) or None, supplier_gstin=words(about.get("gstin")) or None,
        number=words(about.get("number")) or None, day=day_of(about.get("day")), igst=bool(about.get("igst")), lines=lines,
        total=number(about.get("total")), unsure=unsure)


@router.post("/api/purchases/file")
async def read_bill_file(request: Request, caller: Annotated[Caller, needs("purchases.bills.edit")]):
    data = await read_file(request)
    return await run_in_threadpool(lambda: fill_in(caller, bill_of(read_rows(data))))
