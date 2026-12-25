"""Items, stock on hand, corrections and the Excel import."""

from contextlib import suppress
from datetime import date, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from psycopg.errors import CheckViolation, UniqueViolation
from pydantic import BaseModel, BeforeValidator, Field, StringConstraints, ValidationError

from app import approvals
from app.core import Caller, every_store, lock, needs, one_store, update
from app.fields import Name, Note, Paise, Qty
from app.sheets import MAX_ROWS, cell, read_file, read_rows
from app.stock import (
    AVERAGE,
    HELD,
    KIT_PARTS,
    Move,
    NewBatch,
    approve_cuts,
    approve_loss,
    batch_for,
    enter,
)
from app.taxes import times

router = APIRouter()

Barcode = Annotated[
    Annotated[str, Field(max_length=60)] | None,
    BeforeValidator(lambda value: (value.strip() or None) if isinstance(value, str) else value),
]
Unit = Annotated[
    str, StringConstraints(strip_whitespace=True, to_upper=True, min_length=1, max_length=10)
]
Hsn = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^([0-9]{4,8})?$")]
Rate = Annotated[int, Field(ge=0, le=10000)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)]
Level = Annotated[int, Field(ge=0, le=1_000_000_000)]
Salt = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
# Schedules of the Drugs Rules that need a doctor's prescription.
Schedule = Annotated[
    Literal["", "H", "H1", "X"],
    BeforeValidator(lambda value: value.strip().upper() if isinstance(value, str) else value),
]
ScaleCode = Annotated[
    str, BeforeValidator(lambda value: str(value).strip().zfill(5)), StringConstraints(pattern=r"^[0-9]{5}$")
] | None
Pack = Annotated[int, Field(ge=1, le=100)]  # how many a strip holds, when they are sold loose
Count = Annotated[int, Field(ge=0, le=100_000)]
Percent = Annotated[int, Field(ge=0, le=100)]


class NewItem(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    name: Name
    barcode: Barcode = None
    unit: Unit = "PCS"
    hsn: Hsn = ""
    gst_bp: Rate = 0
    price: Paise
    mrp: Paise | None = None
    cost: Paise | None = None
    low_stock: Level = 0
    category: Label = ""
    brand: Label = ""
    wholesale_price: Paise | None = None
    # Anyone buying this many gets the wholesale price, not only wholesale customers.
    wholesale_qty: Qty | None = None
    online: bool = False  # shown on the shop's online page, when the shop chooses what it shows
    is_service: bool = False  # such as a delivery charge or a repair, with no stock
    tracks_batches: bool = False
    tracks_serials: bool = False
    warranty_months: Annotated[int, Field(ge=0, le=600)] = 0
    # Items that differ only in size or colour share a style.
    style: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""
    size: Label = ""
    colour: Label = ""
    salt: Salt = ""  # what a medicine contains, to find others with the same
    schedule: Schedule = ""
    pack: Pack = 1
    rack: Label = ""
    scale_code: ScaleCode = None  # the number of this item in a weighing scale
    case_size: Count = 0
    scheme_buy: Count = 0  # buy this many and get scheme_free more at no price
    scheme_free: Count = 0
    lead_days: Annotated[int, Field(ge=0, le=365)] | None = None  # from an order to its delivery
    order_min: Level = 0  # the least that a supplier sends
    no_gst: Literal["nil", "exempt", "outside"] = "nil"  # why it has no GST, when its rate is 0
    discount_limit: Percent | None = None  # instead of the shop's, such as 0 for milk
    no_commission: bool = False
    ask_price: bool = False  # the cashier types the price, such as for loose vegetables
    shelf_days: Annotated[int, Field(ge=1, le=3650)] | None = None  # how long it lasts when the shop makes or packs it
    opening: Level = 0


class ItemEdit(BaseModel):
    name: Name = None
    barcode: Barcode = None
    unit: Unit = None
    hsn: Hsn = None
    gst_bp: Rate = None
    price: Paise = None
    mrp: Paise | None = None
    cost: Paise | None = None
    low_stock: Level = None
    category: Label = None
    brand: Label = None
    wholesale_price: Paise | None = None
    wholesale_qty: Qty | None = None
    is_service: bool = None
    online: bool = None
    tracks_batches: bool = None
    tracks_serials: bool = None
    warranty_months: Annotated[int, Field(ge=0, le=600)] = None
    style: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = None
    size: Label = None
    colour: Label = None
    salt: Salt = None
    schedule: Schedule = None
    pack: Pack = None
    rack: Label = None
    scale_code: ScaleCode = None
    case_size: Count = None
    scheme_buy: Count = None
    scheme_free: Count = None
    lead_days: Annotated[int, Field(ge=0, le=365)] | None = None
    order_min: Level = None
    no_gst: Literal["nil", "exempt", "outside"] = None
    discount_limit: Percent | None = None
    no_commission: bool = None
    ask_price: bool = None
    shelf_days: Annotated[int, Field(ge=1, le=3650)] | None = None
    active: bool = None


ViewItems = Annotated[Caller, needs("items.list.view")]
EditItems = Annotated[Caller, needs("items.list.edit")]


def list_items(caller: Caller, active_only: bool) -> list[dict]:
    """Stock and cost are left out for people who may not see them."""
    extra = ""
    if caller.can("items.cost.view"):
        extra += f", i.cost, {AVERAGE} AS avg_cost"
    if caller.can("stock.levels.view"):
        extra += ", coalesce(s.qty, 0)::bigint AS stock, coalesce(h.qty, 0)::bigint AS held"
    rows = caller.db.execute(
        "SELECT i.id, i.name, i.barcode, i.unit, i.hsn, i.gst_bp, i.price, i.mrp, i.low_stock, "
        f"      i.category, i.brand, i.style, i.size, i.colour, i.wholesale_price, i.wholesale_qty, "
        "       i.tracks_batches, i.tracks_serials, i.warranty_months, i.is_service, i.online, "
        "       i.salt, i.schedule, i.pack, i.rack, i.scale_code, i.case_size, i.scheme_buy, i.scheme_free, "
        "       i.lead_days, i.order_min, i.ask_price, i.shelf_days, i.discount_limit, i.no_commission, i.no_gst, coalesce(c.codes, '[]') AS barcodes, coalesce(k.parts, '[]') AS parts, "
        f"      i.active, extract(epoch FROM f.changed_at)::bigint AS photo{extra} "
        "FROM items i LEFT JOIN item_photos f ON f.item_id = i.id LEFT JOIN ("
        "  SELECT item_id, sum(qty) AS qty FROM stock_totals GROUP BY item_id"
        ") s ON s.item_id = i.id "
        f"LEFT JOIN (SELECT item_id, sum(qty) AS qty FROM ({HELD}) x GROUP BY item_id) h ON h.item_id = i.id "
        "LEFT JOIN (SELECT item_id, json_agg(json_build_object('code', code, 'qty', qty) ORDER BY code) AS codes "
        "  FROM item_barcodes GROUP BY item_id) c ON c.item_id = i.id "
        f"LEFT JOIN (SELECT kit, json_agg(json_build_object('item_id', item_id, 'qty', qty)) AS parts "
        f"  FROM ({KIT_PARTS}) p GROUP BY kit) k ON k.kit = i.id "
        "WHERE i.active OR NOT %s ORDER BY i.name", (active_only,),
    ).fetchall()
    if caller.can("stock.levels.view"):  # A kit has as many as its scarcest part allows.
        have = {str(row["id"]): row["stock"] for row in rows}
        for row in rows:
            if row["parts"]:
                row["stock"] = min(max(have.get(one["item_id"], 0), 0) // one["qty"] * 1000 for one in row["parts"])
    return rows


@router.get("/api/items")
def items(caller: ViewItems, active_only: bool = False):
    return list_items(caller, active_only)


def refuse_cost(caller: Caller, body: BaseModel) -> None:
    if "cost" in body.model_fields_set and not caller.can("items.cost.view"):
        raise HTTPException(403, "Your role does not allow setting the cost price")


def edit_one(caller: Caller, item_id: UUID, body: ItemEdit) -> None:
    """A cost typed by hand is what the stock did cost, so it replaces the average too."""
    refuse_known_code(caller, body.barcode)
    if body.is_service and caller.db.execute("SELECT 1 FROM items WHERE id = %s AND NOT is_service", (item_id,)).fetchone():
        with every_store(caller):
            if caller.db.execute("SELECT 1 FROM stock_totals WHERE item_id = %s AND qty <> 0", (item_id,)).fetchone():
                raise HTTPException(409, "This item has stock. Correct it to 0 before it becomes a service.")
    if body.unit is not None or body.tracks_batches is False:
        with every_store(caller):
            now = caller.db.execute(
                "SELECT unit, tracks_batches, EXISTS (SELECT FROM stock_totals t WHERE t.item_id = i.id AND t.qty <> 0) AS stock, "
                "  EXISTS (SELECT FROM stock_totals t WHERE t.item_id = i.id AND t.qty <> 0 AND t.batch_id IS NOT NULL) AS batches "
                "FROM items i WHERE id = %s", (item_id,)).fetchone()
        if now and now["stock"] and body.unit is not None and body.unit != now["unit"]:
            raise HTTPException(409, f"This item has stock in {now['unit']}. Correct it to 0 before you change the unit, then enter it again.")
        if now and now["batches"] and body.tracks_batches is False:
            raise HTTPException(409, "Some of its stock is in batches. Correct it to 0 before you turn batches off.")
    if "cost" in body.model_fields_set:
        caller.db.execute(
            "UPDATE items SET avg_cost = %(cost)s WHERE id = %(id)s AND cost IS DISTINCT FROM %(cost)s",
            {"cost": body.cost, "id": item_id},
        )
    update(caller, "items", item_id, body)


def refuse_known_code(caller: Caller, code: str | None) -> None:
    if code and caller.db.execute("SELECT 1 FROM item_barcodes WHERE code = %s", (code,)).fetchone():
        raise HTTPException(409, f"The barcode {code} already belongs to an item")


def insert_item(caller: Caller, item: NewItem) -> None:
    refuse_known_code(caller, item.barcode)
    values = item.model_dump(exclude={"opening"}) | {
        "business_id": caller.business_id, "avg_cost": item.cost,
    }
    caller.db.execute(
        f"INSERT INTO items ({', '.join(values)}) VALUES ({', '.join(['%s'] * len(values))})",
        list(values.values()),
    )
    if item.opening:
        enter(caller, one_store(caller), "opening", [Move(item.id, item.opening)])


@router.post("/api/items", status_code=201)
def add_item(body: NewItem, caller: EditItems):
    refuse_cost(caller, body)
    lock(caller, body.id)
    if caller.db.execute("SELECT 1 FROM items WHERE id = %s", (body.id,)).fetchone():
        return {"id": body.id}
    try:
        insert_item(caller, body)
    except UniqueViolation:
        raise HTTPException(409, "Another item has this name, barcode, scale code, or size and colour") from None
    except CheckViolation:
        raise HTTPException(422, "A size or colour needs a style name") from None
    return {"id": body.id}


class NewItems(BaseModel):
    items: Annotated[list[NewItem], Field(min_length=1, max_length=500)]


@router.post("/api/items/many", status_code=204)
def add_items(body: NewItems, caller: EditItems):
    """All the sizes and colours of a style. Either every item is saved or none is."""
    for item in body.items:
        refuse_cost(caller, item)
    lock(caller, "item import")
    known = caller.db.execute(
        "SELECT id FROM items WHERE id = ANY(%s)", ([item.id for item in body.items],)
    ).fetchall()
    saved = {row["id"] for row in known}
    for item in body.items:
        if item.id in saved:
            continue
        try:
            insert_item(caller, item)
        except UniqueViolation:
            raise HTTPException(409, f"{item.name}: another item has this name, barcode, scale code, or "
                                "size and colour. Nothing was saved.") from None
        except CheckViolation:
            raise HTTPException(422, "A size or colour needs a style name") from None


class StyleEdit(BaseModel):
    """Changes every size and colour of a style together."""

    style: Name
    price: Paise = None
    mrp: Paise | None = None
    gst_bp: Rate = None
    hsn: Hsn = None
    low_stock: Level = None
    category: Label = None
    brand: Label = None
    active: bool = None


@router.patch("/api/styles", status_code=204)
@approvals.guarded("style", "items.list.edit")
def edit_style(body: StyleEdit, caller: EditItems):
    values = body.model_dump(exclude_unset=True, exclude={"style"})
    if not values:
        return
    if body.price is not None:
        approve_cuts(caller, "style", body, [
            (row["name"], row["price"], body.price) for row in caller.db.execute(
                "SELECT name, price FROM items WHERE style <> '' AND lower(style) = lower(%s) ORDER BY name",
                (body.style,),
            )
        ])
    done = caller.db.execute(
        f"UPDATE items SET {', '.join(f'{name} = %s' for name in values)} "
        "WHERE style <> '' AND lower(style) = lower(%s)", (*values.values(), body.style),
    )
    if not done.rowcount:
        raise HTTPException(404, "No such style")


def cuts(item: dict, body: BaseModel) -> list[tuple[str, int, int]]:
    """Which prices of an item get lower: name, old and new."""
    name, new = item["name"], {**item, **body.model_dump(include={"price", "wholesale_price", "wholesale_qty"}, exclude_unset=True)}
    found = [(name, item["price"], new["price"])]
    cheap, before = new["wholesale_price"], item["wholesale_price"]
    if cheap is not None and cheap != before:
        found.append((f"{name}, wholesale", before if before is not None else item["price"], cheap))
    if cheap is not None and new["wholesale_qty"] and new["wholesale_qty"] < (item["wholesale_qty"] or MANY):
        # From now on more people get the wholesale price.
        found.append((f"{name}, from {new['wholesale_qty'] / 1000:g} {item['unit']}", item["price"], cheap))
    return found


MANY = 10**12
PRICED = "SELECT id, name, unit, price, wholesale_price, wholesale_qty FROM items WHERE id = ANY(%s)"


@router.patch("/api/items/{item_id}", status_code=204)
@approvals.guarded("price", "items.list.edit", "item_id")
def edit_item(item_id: UUID, body: ItemEdit, caller: EditItems):
    refuse_cost(caller, body)
    if item := caller.db.execute(PRICED, ([item_id],)).fetchone():
        approve_cuts(caller, "price", body, cuts(item, body), item_id)
    try:
        edit_one(caller, item_id, body)
    except UniqueViolation:
        raise HTTPException(409, "Another item has this name, barcode, scale code, or size and colour") from None
    except CheckViolation:
        raise HTTPException(422, "A size or colour needs a style name") from None


# ---- Barcodes ----


def ean13(number: int) -> str:
    """A shop's own barcode. Codes that start with 2 are set aside for use inside a
    store, so they never clash with a manufacturer's code."""
    digits = f"200{number:09d}"
    total = sum(int(digit) * (3 if place % 2 else 1) for place, digit in enumerate(digits))
    return digits + str(-total % 10)


class Code(BaseModel):
    code: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    qty: Qty = 1000  # how many one scan stands for, such as 12 for a case


class Codes(BaseModel):
    codes: Annotated[list[Code], Field(max_length=20)]


@router.put("/api/items/{item_id}/barcodes", status_code=204)
def set_codes(item_id: UUID, body: Codes, caller: EditItems):
    """The barcodes of an item besides its first one."""
    lock(caller, "item import")
    if not caller.db.execute("SELECT 1 FROM items WHERE id = %s", (item_id,)).fetchone():
        raise HTTPException(404, "No such item")
    wanted = {one.code: one.qty for one in body.codes}
    if taken := caller.db.execute("SELECT name, barcode FROM items WHERE barcode = ANY(%s)", (list(wanted),)).fetchone():
        raise HTTPException(409, f"{taken['barcode']} is already the barcode of {taken['name']}")
    now = {row["code"]: row["qty"] for row in caller.db.execute(
        "SELECT code, qty FROM item_barcodes WHERE item_id = %s", (item_id,))}
    caller.db.execute("DELETE FROM item_barcodes WHERE item_id = %s AND code = ANY(%s)", (
        item_id, [code for code, qty in now.items() if wanted.get(code) != qty]))
    try:
        for code, qty in wanted.items():
            if now.get(code) != qty:
                caller.db.execute("INSERT INTO item_barcodes (business_id, item_id, code, qty) VALUES (%s, %s, %s, %s)",
                                  (caller.business_id, item_id, code, qty))
    except UniqueViolation:
        raise HTTPException(409, "One of these barcodes belongs to another item") from None


class ItemIds(BaseModel):
    item_ids: Annotated[list[UUID], Field(min_length=1, max_length=1000)]


@router.post("/api/items/barcodes")
def create_barcodes(body: ItemIds, caller: EditItems):
    """Give a new barcode to each of these items that has none. Returns all their codes."""
    lock(caller, "item import")
    rows = caller.db.execute(
        "SELECT id, barcode FROM items WHERE id = ANY(%s) ORDER BY name", (body.item_ids,)
    ).fetchall()
    for row in rows:
        while not row["barcode"]:
            last = caller.db.execute(
                "INSERT INTO number_series (business_id, prefix, year, last) "
                "VALUES (%s, 'barcode', '', 1) ON CONFLICT (business_id, prefix, year) "
                "DO UPDATE SET last = number_series.last + 1 RETURNING last",
                (caller.business_id,),
            ).fetchone()["last"]
            code = ean13(last)
            done = caller.db.execute(
                "UPDATE items SET barcode = %s WHERE id = %s "
                "AND NOT EXISTS (SELECT FROM items WHERE barcode = %s)", (code, row["id"], code),
            )
            if done.rowcount:
                row["barcode"] = code
    return rows


# ---- Import ----

COLUMNS = {
    "name": "name", "item": "name", "item name": "name",
    "barcode": "barcode", "unit": "unit", "hsn": "hsn", "hsn code": "hsn",
    "gst %": "gst_bp", "gst": "gst_bp", "gst rate": "gst_bp",
    "selling price": "price", "price": "price", "mrp": "mrp",
    "cost price": "cost", "cost": "cost", "low stock": "low_stock",
    "opening stock": "opening", "stock": "opening", "category": "category", "brand": "brand",
    "wholesale price": "wholesale_price", "wholesale from": "wholesale_qty",
    "style": "style", "size": "size", "colour": "colour", "color": "colour",
    "salt": "salt", "composition": "salt", "schedule": "schedule", "tablets in a strip": "pack",
    "rack": "rack", "scale code": "scale_code", "units in a case": "case_size", "scheme buy": "scheme_buy",
    "scheme free": "scheme_free", "days to deliver": "lead_days", "smallest order": "order_min", "batch": "batch", "batch number": "batch", "expiry": "expires", "expiry date": "expires", "expires": "expires", "company": "brand",
}
SCALE = {"gst_bp": 100, "price": 100, "mrp": 100, "cost": 100, "low_stock": 1000,
         "opening": 1000, "wholesale_price": 100, "wholesale_qty": 1000,
         "pack": 1, "case_size": 1, "scheme_buy": 1, "scheme_free": 1, "lead_days": 1, "order_min": 1000}


@router.post("/api/items/import")
async def import_items(request: Request, caller: EditItems, save: bool = False):
    """Check an Excel or CSV file, and save it only when every row is good.

    Rows match existing items by barcode, or by name when there is no barcode. A new item with
    several batches has a row for each, with its batch, expiry date and stock.
    """
    return await run_in_threadpool(import_rows, caller, await read_file(request), save)


def expiry(value) -> date:
    """A date as Excel keeps it, or as people and packs write it. A month means its last day."""
    if isinstance(value, datetime | date):
        return value.date() if isinstance(value, datetime) else value
    text = str(value).strip().replace(".", "-").replace("/", "-")
    for form in ("%Y-%m-%d", "%d-%m-%Y", "%d-%m-%y"):
        with suppress(ValueError):
            return datetime.strptime(text, form).date()
    for form in ("%m-%Y", "%m-%y", "%b-%Y", "%b-%y"):
        with suppress(ValueError):
            first = datetime.strptime(text, form).date()
            return (first + timedelta(days=31)).replace(day=1) - timedelta(days=1)
    raise ValueError(f"'{value}' is not an expiry date, such as 03/27")


def import_rows(caller: Caller, data: bytes, save: bool) -> dict:
    rows = read_rows(data)
    header = [str(value or "").strip().lower() for value in (rows[0] if rows else [])]
    fields = [COLUMNS.get(title) for title in header]
    if "name" not in fields or "price" not in fields:
        raise HTTPException(422, "The first row must have the columns Name and Selling price")
    if len(rows) > MAX_ROWS + 1:
        raise HTTPException(422, f"Import up to {MAX_ROWS:,} items at a time")
    if "cost" in fields and not caller.can("items.cost.view"):
        raise HTTPException(403, "Your role does not allow setting the cost price")

    lock(caller, "item import")
    existing = caller.db.execute("SELECT id, lower(name) AS name, barcode FROM items").fetchall()
    by_name = {row["name"]: row["id"] for row in existing}
    by_barcode = {row["barcode"]: row["id"] for row in existing if row["barcode"]}
    seen, errors, new, changed = {}, [], [], []
    stocks: dict[UUID, list[tuple[NewBatch, int, int, int | None]]] = {}  # of new items, for each batch
    for number, row in enumerate(rows[1:], start=2):
        values = {
            field: value for field, value in zip(fields, row, strict=False)
            if field and value is not None and str(value).strip()
        }
        if not values:
            continue
        try:
            batch, expires = values.pop("batch", None), values.pop("expires", None)
            batch = batch and NewBatch(number=str(cell("batch", batch, SCALE)), expires=expires and expiry(expires))
            item = NewItem(**{field: cell(field, value, SCALE) for field, value in values.items()})
        except ValidationError as error:
            first = error.errors()[0]
            errors.append({"row": number, "problem": f"{first['loc'][0]}: {first['msg']}"})
            continue
        except ValueError as error:
            errors.append({"row": number, "problem": str(error)})
            continue
        keys = {("name", item.name.lower())} | ({("barcode", item.barcode)} if item.barcode else set())
        repeat = next((seen[key] for key in keys if key in seen), None)
        first = next((one for one in new if one.name.lower() == item.name.lower()), None)
        if repeat and first and batch and first.id in stocks and batch.number.lower() not in {
                one.number.lower() for one, *_ in stocks[first.id]}:
            stocks[first.id].append((batch, item.opening, item.price, item.mrp))
            continue
        if repeat:
            errors.append({"row": number, "problem": f"Same name or barcode as row {repeat}"})
            continue
        seen.update(dict.fromkeys(keys, number))
        same_code, same_name = by_barcode.get(item.barcode), by_name.get(item.name.lower())
        if same_code and same_name and same_code != same_name:
            errors.append(
                {"row": number, "problem": "The name and the barcode belong to two different items"}
            )
        elif match := same_code or same_name:
            changed.append((match, item))
        else:
            new.append(item)
            if batch:
                stocks[item.id] = [(batch, item.opening, item.price, item.mrp)]

    result = {"new": len(new), "changed": len(changed), "errors": errors[:100], "saved": False}
    if save and not errors:
        try:
            medical = caller.db.execute("SELECT medical FROM businesses").fetchone()["medical"]
            for item in new:
                item.tracks_batches = medical or item.id in stocks  # Every medicine has a batch and an expiry date.
                if batches := stocks.get(item.id):
                    item.opening = 0
                insert_item(caller, item)
                if batches:
                    enter(caller, one_store(caller), "opening", [
                        Move(item.id, qty, batch_for(caller, item.id, batch, price, mrp)) for batch, qty, price, mrp in batches if qty])
            before = {row["id"]: row for row in caller.db.execute(PRICED, ([one for one, _ in changed],))}
            approve_cuts(caller, None, None, [cut for one, item in changed for cut in cuts(before[one], item)])
            for item_id, item in changed:
                # Opening stock is only for new items. Existing stock needs a correction.
                sent = item.model_dump(include=item.model_fields_set - {"opening", "id"})
                edit_one(caller, item_id, ItemEdit(**sent))
        except UniqueViolation:
            raise HTTPException(
                409, "Two items would end up with the same name, barcode, or size and colour. "
                "Nothing was saved."
            ) from None
        except CheckViolation:
            raise HTTPException(422, "A size or colour needs a style. Nothing was saved.") from None
        result["saved"] = True
    return result


# ---- Stock ----

# What other stores have sent of item i that has not been received yet.
ON_THE_WAY = (
    "SELECT sum(l.qty) FROM transfer_lines l JOIN transfers t ON t.id = l.transfer_id "
    "WHERE l.item_id = i.id AND (current_store() IS NULL OR t.to_store = current_store()) "
    "  AND NOT EXISTS (SELECT FROM transfer_receipts r WHERE r.transfer_id = t.id)"
)


# The stores where item i is at or below that store's own level.
LOW_STORES = (
    "ARRAY(SELECT s.name FROM store_levels o JOIN stores s ON s.id = o.store_id "
    "  WHERE o.item_id = i.id AND o.low_stock > 0 AND o.low_stock >= coalesce((SELECT sum(t.qty) "
    "    FROM stock_totals t WHERE t.item_id = i.id AND t.store_id = o.store_id), 0) ORDER BY s.name)"
)


@router.get("/api/stock")
def stock(caller: Annotated[Caller, needs("stock.levels.view")]):
    show_cost = caller.can("items.cost.view")
    rows = caller.db.execute(
        "SELECT i.id, i.name, i.barcode, i.unit, coalesce(v.low_stock, i.low_stock) AS low_stock, "
        "       v.low_stock IS NOT NULL AS own_level, " + LOW_STORES + " AS low_stores, "
        f"      {AVERAGE} AS cost, i.category, i.brand, "
        "       i.style, i.size, i.colour, i.tracks_batches, i.pack, i.rack, "
        "       coalesce(sum(m.qty), 0)::bigint AS stock, coalesce((" + ON_THE_WAY + "), 0)"
        "         ::bigint AS on_the_way, "
        f"      coalesce((SELECT sum(h.qty) FROM ({HELD}) h WHERE h.item_id = i.id), 0)::bigint AS held "
        "FROM items i LEFT JOIN stock_totals m ON m.item_id = i.id "
        "LEFT JOIN store_levels v ON v.item_id = i.id AND v.store_id = current_store() "
        "WHERE NOT i.is_service GROUP BY i.id, v.low_stock HAVING i.active OR coalesce(sum(m.qty), 0) <> 0 ORDER BY i.name"
    ).fetchall()
    for row in rows:
        cost = row.pop("cost")
        if show_cost:
            row["value"] = None if cost is None else round(max(row["stock"], 0) * cost / 1000)
    return rows


class StoreLevel(BaseModel):
    item_id: UUID
    low_stock: Level | None  # None goes back to the item's own level


@router.post("/api/stock/levels", status_code=204)
def set_level(body: StoreLevel, caller: EditItems):
    """When the chosen store should be warned that an item runs low."""
    store = one_store(caller)
    if not caller.db.execute("SELECT 1 FROM items WHERE id = %s", (body.item_id,)).fetchone():
        raise HTTPException(404, "No such item")
    if body.low_stock is None:
        caller.db.execute(
            "DELETE FROM store_levels WHERE store_id = %s AND item_id = %s", (store, body.item_id)
        )
        return
    caller.db.execute(
        "INSERT INTO store_levels (business_id, store_id, item_id, low_stock) VALUES (%s, %s, %s, %s) "
        "ON CONFLICT (business_id, store_id, item_id) DO UPDATE SET low_stock = excluded.low_stock",
        (caller.business_id, store, body.item_id, body.low_stock),
    )


class Correction(BaseModel):
    id: UUID
    item_id: UUID
    batch_id: UUID | None = None
    counted: Annotated[int, Field(ge=0, le=1_000_000_000)] | None = None
    change: Annotated[int, Field(ge=-1_000_000_000, le=1_000_000_000)] | None = None
    reason: Annotated[Note, Field(min_length=1)]


@router.post("/api/stock/corrections", status_code=204)
@approvals.guarded("correction", "stock.adjustments.edit")
def correct_stock(
    body: Correction, caller: Annotated[Caller, needs("stock.adjustments.edit")]
):
    """Give either the counted quantity or the change, with a reason."""
    if (body.counted is None) == (body.change is None):
        raise HTTPException(422, "Enter either the counted quantity or the change")
    lock(caller, body.item_id)
    with every_store(caller):
        done = caller.db.execute("SELECT 1 FROM stock_moves WHERE id = %s", (body.id,)).fetchone()
    if done:
        return
    store = one_store(caller)
    item = caller.db.execute("SELECT name, unit, price FROM items WHERE id = %s", (body.item_id,)).fetchone()
    if not item:
        raise HTTPException(404, "No such item")
    if body.batch_id and not caller.db.execute(
        "SELECT 1 FROM batches WHERE id = %s AND item_id = %s", (body.batch_id, body.item_id)
    ).fetchone():
        raise HTTPException(404, "No such batch of this item")
    change = body.change
    if change is None:
        change = body.counted - caller.db.execute(
            "SELECT coalesce(sum(qty), 0)::bigint AS n FROM stock_totals WHERE item_id = %s "
            "AND store_id = %s AND (%s::uuid IS NULL OR batch_id = %s)",
            (body.item_id, store, body.batch_id, body.batch_id),
        ).fetchone()["n"]
    if change < 0:
        approve_loss(caller, "correction", body, times(item["price"], -change),
                     f"Take {-change / 1000:g} {item['unit']} of {item['name']} off the stock", store, body.reason)
    if change:
        enter(caller, store, "adjustment", [Move(body.item_id, change, body.batch_id, body.id)],
              note=body.reason)



@router.get("/api/stock/moves")
def stock_moves(
    caller: Annotated[Caller, needs("stock.adjustments.view")],
    item_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
):
    return caller.db.execute(
        "SELECT m.id, m.at, i.name AS item, i.unit, i.pack, m.qty, m.kind, m.note, "
        "       coalesce(b.number, '') AS batch, "
        "       coalesce(d.number, t.number) AS number, u.name AS by, s.name AS store "
        "FROM stock_moves m JOIN items i ON i.id = m.item_id JOIN users u ON u.id = m.user_id "
        "JOIN stores s ON s.id = m.store_id LEFT JOIN documents d ON d.id = m.document_id "
        "LEFT JOIN batches b ON b.id = m.batch_id LEFT JOIN transfers t ON t.id = m.transfer_id "
        "WHERE %(item)s::uuid IS NULL OR m.item_id = %(item)s "
        "ORDER BY m.at DESC LIMIT %(limit)s", {"item": item_id, "limit": limit},
    ).fetchall()
