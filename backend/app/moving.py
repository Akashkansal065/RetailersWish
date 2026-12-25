"""Moving in from other shop software: Tally's own XML file, and the Excel or CSV lists that Vyapar, Marg,
Busy and others write. Each of them calls its columns something else, so the columns are guessed here, the
person puts the guess right on the screen, and then the usual imports take over."""

import re
from collections.abc import Iterable, Iterator
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal
from xml.etree.ElementTree import Element, ParseError

from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import fromstring
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool

from app import items, parties
from app.core import Caller, needs
from app.sheets import MAX_ROWS, read_file, read_rows

router = APIRouter()

MAX_XML = 25_000_000
What = Literal["items", "customers", "suppliers"]
Edit = Annotated[Caller, needs("items.list.edit", "customers.list.edit", "suppliers.list.edit")]
MAY = {"items": "items.list.edit", "customers": "customers.list.edit", "suppliers": "suppliers.list.edit"}

# field: what other software calls it, in small letters and without signs. The first is what our own import calls it.
ITEM_NAMES = {
    "name": ("name", "item name", "item", "product name", "product", "particulars", "description", "stock item", "medicine name", "item description"),
    "barcode": ("barcode", "bar code", "item code", "ean", "ean code", "upc", "product code", "code", "alias"),
    "unit": ("unit", "base unit", "base unit x", "units", "uom", "primary unit", "unit of measurement", "unit name"),
    "hsn": ("hsn", "hsn code", "hsn sac", "hsn sac code", "sac", "hsn code sac"),
    "gst_bp": ("gst", "gst rate", "tax rate", "tax", "igst", "igst rate", "gst percent", "tax percent", "tax percentage", "gst tax", "total gst", "tax category"),
    "price": ("selling price", "sale price", "price", "sales price", "s rate", "sale rate", "rate a", "sales rate", "selling rate", "retail price", "rate", "retail rate"),
    "mrp": ("mrp", "m r p", "maximum retail price", "default mrp"),
    "cost": ("cost price", "cost", "purchase price", "purchase rate", "p rate", "pur rate", "buying price", "landing cost", "landing price", "purchase cost", "opening rate"),
    "opening": ("opening stock", "stock", "opening stock quantity", "opening quantity", "current stock", "current stock quantity", "closing stock", "closing balance", "cl stock",
                "balance", "balance qty", "qty", "quantity", "stock quantity", "opening balance", "stock in hand", "available quantity", "closing quantity", "current quantity"),
    "low_stock": ("low stock", "minimum stock quantity", "minimum stock", "min stock", "reorder level", "re order level", "min stock quantity", "low stock limit"),
    "category": ("category", "item category", "group", "item group", "stock group", "product group", "under group"),
    "brand": ("brand", "company", "manufacturer", "mfg", "mfr", "company name", "marketed by", "mfg company", "brands"),
    "salt": ("salt", "composition", "salt name", "generic name", "generic", "content", "salt composition"),
    "pack": ("tablets in a strip", "pack", "packing", "conversion", "strip", "unit 2nd"),
    "schedule": ("schedule", "drug schedule", "sch"),
    "rack": ("rack", "item location", "location", "shelf", "rack no"),
    "batch": ("batch", "batch number", "batch no", "batch name"),
    "expires": ("expiry", "expiry date", "exp date", "exp", "expires", "exp dt"),
    "wholesale_price": ("wholesale price", "rate b", "wholesale rate", "w s rate"),
    "style": ("style",), "size": ("size",), "colour": ("colour", "color"),
    "inclusive": ("inclusive of tax", "tax inclusive", "sale price tax type", "sale price inclusive of tax", "taxes included in sale price"),
}
PARTY_NAMES = {
    "name": ("name", "party name", "customer name", "supplier name", "customer", "supplier", "ledger name", "account name", "particulars", "ledger", "party", "contact name", "vendor name"),
    "phone": ("phone", "phone number", "mobile", "mobile number", "mobile no", "phone no", "contact number", "contact no", "contact", "tel", "phone 1", "mobile 1"),
    "gstin": ("gstin", "gst number", "gstin number", "gstin no", "gst no", "gstin uin", "gst"),
    "address": ("address", "billing address", "address 1", "party address"),
    "city": ("town", "city", "station", "place", "area"),
    "pincode": ("pin code", "pincode", "pin", "zip code"),
    "opening": ("opening due", "opening balance", "balance", "due", "closing balance", "outstanding", "amount", "receivable", "receivable balance", "current balance", "to receive",
                "balance amount", "outstanding amount", "debit"),
    "advance": ("payable", "payable balance", "to pay", "credit"),
    "side": ("dr cr", "type", "balance type", "drcr", "cr dr"),
    "credit_limit": ("credit limit", "limit"),
    "credit_days": ("credit days", "credit period", "due days", "payment terms"),
    "drug_licence": ("drug licence", "dl no", "drug license", "d l no", "dl number", "drug licence no", "dl no 1"),
}
UNITS = {
    "PCS": ("nos", "no", "number", "numbers", "pcs", "pc", "piece", "pieces", "unit", "units", "each", "ea", "not applicable"),
    "KGS": ("kg", "kgs", "kilogram", "kilograms", "kilo"), "GMS": ("g", "gm", "gms", "gram", "grams"), "LTR": ("l", "lt", "ltr", "ltrs", "litre", "litres", "liter"),
    "MLT": ("ml", "mlt", "millilitre"), "MTR": ("m", "mtr", "mtrs", "meter", "meters", "metre", "metres"), "DOZ": ("doz", "dozen", "dozens", "dz"),
    "PAC": ("pac", "pack", "packs", "packet", "packets", "pkt"), "BOX": ("box", "boxes"), "SET": ("set", "sets"), "PRS": ("prs", "pair", "pairs"), "BTL": ("btl", "bottle", "bottles"),
}
UNIT_OF = {name: code for code, names in UNITS.items() for name in names}


def plain(text) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).split())


def guess(titles: list[str], names: dict[str, tuple[str, ...]]) -> list[str]:
    """The field of each column, or "" when it is not needed. No two columns get the same field, and
    the names are written with the surest one first."""
    found = [""] * len(titles)
    known = [plain(title) for title in titles]
    for field, options in names.items():
        for option in options:
            if option in known and not found[place := known.index(option)]:
                found[place] = field
                break
    return found


# ---- What a cell says ----


def number(value) -> Decimal | None:
    """The first number in a cell, such as 18 in "GST@18%", or None."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int | float):
        return Decimal(str(value))
    text = str(value).strip().replace(",", "")
    found = re.search(r"-?\d+(?:\.\d+)?|-?\.\d+", text)
    try:
        amount = Decimal(found[0]) if found else None
    except InvalidOperation:
        return None
    return -amount if amount is not None and re.fullmatch(r"\(.*\)", text) else amount


def rounded(amount: Decimal, places: int = 2) -> str:
    return str(round(amount, places))


def item_row(one: dict, above_tax: bool) -> dict:
    """The cells of one item as our own import wants them."""
    row = {field: str(value).strip() for field, value in one.items() if value is not None and str(value).strip() and field != "expires"}
    if one.get("expires"):
        row["expires"] = one["expires"]
    if "name" not in row:
        return {}
    row["name"] = " ".join(row["name"].split())[:120]
    if isinstance(one.get("barcode"), float):
        row["barcode"] = str(int(one["barcode"]))
    for field in ("price", "mrp", "cost", "wholesale_price", "opening", "low_stock", "gst_bp"):
        if field in row:
            amount = number(one[field])
            row.pop(field)
            if amount is not None and (amount > 0 or field == "gst_bp"):  # Stock below zero is a mistake of the old software.
                row[field] = rounded(amount, 3 if field in ("opening", "low_stock") else 2)
    # Prices here have the GST in them.
    side = plain(one.get("inclusive"))
    if side.startswith(("excl", "without", "n")) or (above_tax and not side):
        for field in ("price", "wholesale_price"):
            if field in row:
                row[field] = rounded(Decimal(row[field]) * (100 + Decimal(row.get("gst_bp", "0"))) / 100)
    row.pop("inclusive", None)
    if "unit" in row:
        row["unit"] = UNIT_OF.get(plain(row["unit"]), row["unit"].upper()[:10])
    if "hsn" in row:
        digits = re.sub(r"\.0$", "", row["hsn"]).replace(" ", "")
        row["hsn"] = digits.zfill(len(digits) + len(digits) % 2) if digits.isdigit() and 3 <= len(digits) <= 8 else ""
    if "pack" in row:  # 10'S, 1X10 or 15 TAB. A size such as 100ML is no strip.
        strip = re.fullmatch(r"(?:1\s*[x*]\s*)?(\d{1,3})\s*(?:'?\s*s|tabs?|caps?|tablets?|capsules?)?\.?", row["pack"].lower())
        if strip and 1 <= int(strip[1]) <= 100:
            row["pack"] = strip[1]
        else:
            del row["pack"]
    if "schedule" in row and row["schedule"].upper().replace("SCHEDULE", "").strip() not in ("H", "H1", "X"):
        del row["schedule"]
    if "price" not in row:
        if "mrp" in row:
            row["price"] = row["mrp"]
        else:
            row |= {"price": "0", "ask_price": "true"}  # The cashier types it, so that nothing is sold for nothing.
    return {field: value for field, value in row.items() if value != ""}


def party_row(one: dict, kind: str) -> dict:
    row = {field: str(value).strip() for field, value in one.items() if value is not None and str(value).strip()}
    if "name" not in row:
        return {}
    row["name"] = " ".join(row["name"].split())[:120]
    for field in ("phone", "pincode"):
        if isinstance(one.get(field), float):
            row[field] = str(int(one[field]))
    if "phone" in row:
        row["phone"] = re.split(r"[,/;]", row["phone"])[0].strip()[:20]
    owed, side = number(one.get("opening")), plain(one.get("side")) or plain(re.sub(r"[\d.,\s-]", "", str(one.get("opening") or "")))
    if owed is not None and side in ("cr", "dr", "credit", "debit", "payable", "receivable"):
        # A customer owes on the debit side, and a supplier is owed on the credit side.
        owed = abs(owed) if side.startswith(("d", "r")) == (kind == "customer") else -abs(owed)
    if (other := number(one.get("advance"))) is not None and other:
        owed = (owed or 0) - abs(other) if kind == "customer" else abs(other) - (owed or 0)
    for field in ("side", "advance", "opening"):
        row.pop(field, None)
    if owed:
        row["opening"] = rounded(owed)
    for field in ("credit_limit", "credit_days"):
        if field in row:
            amount = number(one[field])
            row.pop(field)
            if amount is not None and amount > 0:
                row[field] = rounded(amount) if field == "credit_limit" else str(int(amount))
    return row


# ---- Tally ----


def tally(data: bytes) -> Element:
    """Tally writes signs such as &#4; that no XML may have, and often two bytes for each letter."""
    try:
        text = data.decode("utf-16") if data[:2] in (b"\xff\xfe", b"\xfe\xff") else data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
    text = re.sub(r"&#(?:0*(?:[0-9]|[12][0-9]|3[01])|x0*1?[0-9a-fA-F]);", "", text)
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", re.sub(r"^\s*<\?xml[^>]*\?>", "", text)).replace("UDF:", "UDF_")
    try:
        root = fromstring(text)
    except (ParseError, DefusedXmlException, ValueError):
        raise HTTPException(422, "This file could not be read. In Tally choose the format XML.") from None
    if root.find(".//STOCKITEM") is None and root.find(".//LEDGER") is None:
        raise HTTPException(422, "There are no items or ledgers in this file. Export the masters from Tally.")
    return root


def last(node: Element, *names: str) -> str:
    """The value that counts now. Tally lists older ones first."""
    for name in names:
        texts = [one.text.strip() for one in node.iter(name) if one.text and one.text.strip()]
        if texts:
            return texts[-1]
    return ""


def own(node: Element, name: str) -> str:
    return (node.findtext(name) or "").strip()


def top(name: str, parent: dict[str, str]) -> str:
    seen = set()
    while name and name not in seen and parent.get(name) and plain(parent[name]) != "primary":
        seen.add(name)
        name = parent[name]
    return name


def tally_items(root: Element) -> Iterator[dict]:
    for one in root.iter("STOCKITEM"):
        name = one.get("NAME") or own(one, "NAME")
        rates = [rate for rate in one.iter("RATEDETAILS.LIST") if plain(own(rate, "GSTRATEDUTYHEAD")) in ("igst", "integrated tax")]
        codes = [text.text.strip() for text in one.iter() if text.tag in ("NAME", "MAILINGNAME") and text.text and re.fullmatch(r"\d{8,14}", text.text.strip())]
        row = {
            "name": name, "category": own(one, "PARENT") if plain(own(one, "PARENT")) != "primary" else "", "unit": own(one, "BASEUNITS"),
            "hsn": last(one, "HSNCODE", "HSN"), "gst_bp": next((own(rate, "GSTRATE") for rate in reversed(rates) if own(rate, "GSTRATE")), ""),
            "price": "".join(last(price, "RATE") for price in one.findall("STANDARDPRICELIST.LIST")[-1:]), "mrp": last(one, "MRPRATE"),
            "cost": (own(one, "OPENINGRATE") or "".join(last(price, "RATE") for price in one.findall("STANDARDCOSTLIST.LIST")[-1:])).lstrip("-"),
            "opening": own(one, "OPENINGBALANCE"), "barcode": codes[0] if codes else "",
        }
        batches = [batch for batch in one.findall("BATCHALLOCATIONS.LIST") if plain(own(batch, "BATCHNAME")) not in ("", "primary batch")
                   and (number(own(batch, "OPENINGBALANCE")) or 0) > 0]
        if not batches:
            yield row
        for batch in batches:
            yield row | {"batch": own(batch, "BATCHNAME"), "expires": last(batch, "EXPIRYPERIOD") or None, "opening": own(batch, "OPENINGBALANCE")}


def tally_ledgers(root: Element) -> Iterator[tuple[Element, str]]:
    """Each ledger with the group at the top of its groups, such as "sundry debtors"."""
    parent = {plain(one.get("NAME") or own(one, "NAME")): plain(own(one, "PARENT")) for one in root.iter("GROUP")}
    known = ("sundry debtors", "sundry creditors", "bank accounts", "cash in hand", "bank od a c", "stock in hand", "loans liability", "duties taxes")
    for one in root.iter("LEDGER"):
        group = plain(own(one, "PARENT"))
        seen = set()
        while group not in known and parent.get(group) and parent[group] != "primary" and group not in seen:
            seen.add(group)
            group = parent[group]
        yield one, group


def tally_parties(root: Element, kind: str) -> Iterator[dict]:
    for one, group in tally_ledgers(root):
        if group != ("sundry debtors" if kind == "customer" else "sundry creditors"):
            continue
        owed = number(own(one, "OPENINGBALANCE")) or Decimal(0)  # less than zero is a debit
        yield {
            "name": one.get("NAME") or own(one, "NAME"), "phone": own(one, "LEDGERMOBILE") or own(one, "LEDGERPHONE"),
            "gstin": last(one, "PARTYGSTIN", "GSTIN"), "address": ", ".join(line.text.strip() for line in one.iter("ADDRESS") if line.text and line.text.strip()),
            "pincode": last(one, "PINCODE"), "opening": -owed if kind == "customer" else owed,
            "credit_limit": (own(one, "CREDITLIMIT") or "").lstrip("-"), "credit_days": own(one, "BILLCREDITPERIOD"),
        }


# Where a group of Tally belongs in our books. The rest is for a person to choose.
ACCOUNTS = {"bank accounts": "bank", "cash in hand": "cash", "capital account": "capital", "loans liability": "loans", "secured loans": "loans", "unsecured loans": "loans",
            "fixed assets": "equipment", "reserves surplus": "capital", "bank od a c": "loans", "bank occ a c": "loans"}


@router.post("/api/move-in/accounts")
async def other_balances(request: Request, caller: Annotated[Caller, needs("money.accounts.edit")]):
    """What Tally's other ledgers held, such as the bank and a loan. The person says which account each
    is, and saves them as one journal entry."""
    data = await read_file(request, MAX_XML)

    def read() -> list[dict]:
        found = []
        for one, group in tally_ledgers(tally(data)):
            amount = -(number(own(one, "OPENINGBALANCE")) or Decimal(0))
            if amount and group not in ("sundry debtors", "sundry creditors", "stock in hand") and plain(one.get("NAME")) != "profit loss a c":
                found.append({"name": one.get("NAME"), "group": own(one, "PARENT"), "amount": round(amount * 100), "account": ACCOUNTS.get(group, "")})
        return found
    return await run_in_threadpool(read)


# ---- Any list ----


def table(data: bytes, names: dict[str, tuple[str, ...]], most: int = MAX_ROWS) -> tuple[int, list[str], list[tuple]]:
    """Where the titles are, the titles and the rows under them. Reports often begin with the shop's name."""
    rows = read_rows(data, most)
    if len(rows) > most + 1:
        raise HTTPException(422, f"Import up to {most:,} rows at a time")
    looks = [sum(1 for field in guess(row, names) if field) for row in rows[:20]]
    best = max(range(len(looks)), key=lambda place: (looks[place], -place), default=None)
    if best is None or not any(rows[best]):
        raise HTTPException(422, "This file is empty")
    # Excel hands over empty columns at the right as well.
    wide = max(at + 1 for row in rows[best:] for at, value in enumerate(row) if value not in (None, ""))
    titles = [str(title or "").strip() for title in rows[best]][:wide]
    return best, titles + [""] * (wide - len(titles)), rows[best + 1:]


Columns = Annotated[str | None, Query(max_length=2000)]


@router.post("/api/move-in")
async def move_in(request: Request, caller: Edit, what: What, columns: Columns = None, above_tax: bool = False, leave_out: bool = False, save: bool = False):
    """Checks a file, and saves it when asked. columns says what each column is, separated by commas, when
    the guess was not right. With leave_out the rows with a mistake are left out."""
    if not caller.can(MAY[what]):
        raise HTTPException(403, "Your role does not allow this")
    data = await read_file(request, MAX_XML)
    return await run_in_threadpool(bring_in, caller, data, what, columns, above_tax, leave_out, save)


def bring_in(caller: Caller, data: bytes, what: What, columns: str | None, above_tax: bool, leave_out: bool, save: bool) -> dict:
    names = ITEM_NAMES if what == "items" else PARTY_NAMES
    kind = what.removesuffix("s")
    shown = None
    first = 2
    if data.lstrip()[:1] == b"<" or data[:2] in (b"\xff\xfe", b"\xfe\xff") or data[:4] == b"\xef\xbb\xbf<":
        root = tally(data)
        found: Iterable[dict] = tally_items(root) if what == "items" else tally_parties(root, kind)
    else:
        place, titles, rows = table(data, names)
        fields = columns.split(",") if columns is not None else guess(titles, names)
        if len(fields) != len(titles) or not {*names, ""}.issuperset(fields) or len(chosen := [one for one in fields if one]) != len(set(chosen)):
            raise HTTPException(422, "Choose each kind of column once")
        shown = [{"title": title, "field": field, "examples": [str(row[at]) for row in rows[:40] if at < len(row) and row[at] not in (None, "")][:3]}
                 for at, (title, field) in enumerate(zip(titles, fields, strict=True))]
        if "name" not in fields:
            return {"columns": shown, "new": 0, "changed": 0, "errors": [{"row": place + 1, "problem": "Say which column has the name"}], "saved": False, "asks": 0}
        found = [dict(zip(fields, row, strict=False)) for row in rows]
        first = place + 2
    rows = [item_row(one, above_tax) if what == "items" else party_row(one, kind) for one in found]
    module = items if what == "items" else parties
    title_of = {field: title for title, field in reversed(module.COLUMNS.items())}
    used = sorted({field for row in rows for field in row if field in title_of})
    if not rows or not used:
        raise HTTPException(422, "There is nothing of this kind in the file")
    sheet = [tuple(title_of[field] for field in used), *(tuple(row.get(field) for field in used) for row in rows)]
    result = items.import_table(caller, sheet, save, first, leave_out) if what == "items" else parties.import_table(caller, kind, sheet, save, first, leave_out)
    return result | {"columns": shown, "asks": sum(1 for row in rows if row.get("ask_price"))}
