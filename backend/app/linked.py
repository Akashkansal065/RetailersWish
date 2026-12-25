"""Orders and bills between a supplier and its customers.

A customer's account link (app/statements.py) also takes orders, when the shop allows it. When the
customer runs a shop in this app, it keeps that link with its supplier. Then its purchase orders go
over by themselves, and the supplier's bills fill in the form for a purchase. Both sides see only
what belongs to this one account: the token is the key, and each step is limited to one business.
"""

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from psycopg import Connection
from pydantic import BaseModel, Field, StringConstraints

from app import documents
from app.bill_files import FileLine, ReadBill, fill_in, simple
from app.core import IST, Caller, every_store, lock, needs
from app.db import limit_to_store, transaction
from app.fields import Note, Qty, rupees
from app.offers import free_for, price_for
from app.online import STATE, answer, unanswered
from app.parties import find_party
from app.price_lists import price_lists
from app.purchases import shares_of
from app.push import tell
from app.registrations import registrations
from app.sale_orders import SaleOrder, SaleOrderLine, save_order
from app.taxes import divide, round_off, times

router = APIRouter()

PER_HOUR = 20  # orders of one customer
DAYS = 120  # of the supplier's bills
GONE = "This link does not work any more. Please ask the shop."
Token = Annotated[str, Field(max_length=60)]


def look_in(db: Connection, business: UUID) -> Caller:
    """The other shop, seen by someone without any permission there."""
    none = frozenset()
    return Caller(db, None, business, False, none, none, none, None, None, None)


@contextmanager
def at_supplier(caller: Caller, party_id: UUID) -> Iterator[tuple[Caller, UUID]]:
    """Work inside the supplier's shop on the account it keeps for this one. After an error the
    whole request is undone, so the way back is only needed when all went well."""
    link = caller.db.execute("SELECT token FROM supplier_links WHERE party_id = %s", (party_id,)).fetchone()
    if not link:
        raise HTTPException(409, "This supplier is not connected yet")
    found = caller.db.execute("SELECT * FROM find_statement_link(%s)", (link["token"],)).fetchone()
    if not found:
        raise HTTPException(409, "The supplier's link does not work any more. Ask them for a new one.")
    enter(caller.db, found["business_id"])
    yield look_in(caller.db, found["business_id"]), found["party_id"]
    enter(caller.db, caller.business_id)
    limit_to_store(caller.db, caller.store)


def enter(db: Connection, business: UUID) -> None:
    db.execute("SELECT set_config('app.business_id', %s, true)", (str(business),))
    limit_to_store(db, None)


# ---- What a known customer can order, at their own prices ----


def goods(shop: Caller, party_id: UUID) -> tuple[dict, dict[UUID, dict]]:
    party = shop.db.execute(
        "SELECT id, name, phone, address, wholesale, price_list_id, drug_licence FROM parties WHERE id = %s", (party_id,)).fetchone()
    party["list"] = next((one for one in price_lists(shop, True) if one["id"] == party["price_list_id"]), None)
    items = shop.db.execute(
        "SELECT i.id, i.name, i.barcode, i.unit, i.price, i.mrp, i.category, i.brand, i.pack, i.case_size, i.wholesale_price, i.wholesale_qty, "
        "  i.scheme_buy, i.scheme_free, coalesce(m.qty, 0) > 0 AS available "
        "FROM items i LEFT JOIN (SELECT item_id, sum(qty) AS qty FROM stock_totals GROUP BY item_id) m ON m.item_id = i.id "
        # Medicines on a prescription only go to someone with a drug licence.
        "WHERE i.active AND NOT i.is_service AND i.price > 0 AND (i.schedule = '' OR %s) ORDER BY i.category = '', i.category, i.name",
        (bool(party["drug_licence"]),)).fetchall()
    return party, {row["id"]: row for row in items}


def their_price(party: dict, item: dict, qty: int) -> int:
    return price_for(item, qty, item["price"], party["wholesale"], party["list"])[0]


class Wanted(BaseModel):
    item_id: UUID
    qty: Annotated[Qty, Field(le=100_000_000)]


class LinkOrder(BaseModel):
    id: UUID
    note: Note = ""
    lines: Annotated[list[Wanted], Field(min_length=1, max_length=500)]


def place(shop: Caller, party_id: UUID, order: LinkOrder, ref: str = "") -> dict:
    """Puts it among the shop's online orders. The prices are the shop's, never what was sent."""
    db = shop.db
    db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"{party_id}:orders",))
    if done := db.execute("SELECT total FROM online_orders WHERE id = %s AND party_id = %s", (order.id, party_id)).fetchone():
        return done
    if not db.execute("SELECT link_orders FROM businesses").fetchone()["link_orders"]:
        raise HTTPException(409, "This shop does not take orders here. Please call them.")
    lately = db.execute(
        "SELECT count(*) AS n FROM online_orders WHERE party_id = %s AND at > now() - interval '1 hour'", (party_id,)).fetchone()["n"]
    if lately >= PER_HOUR:
        raise HTTPException(429, "Too many orders just now. Please call the shop.")
    party, items = goods(shop, party_id)
    if any(line.item_id not in items for line in order.lines) or len({line.item_id for line in order.lines}) < len(order.lines):
        raise HTTPException(422, "Something on this order is no longer sold. Reload the page.")
    lines = [
        {"item_id": str(line.item_id), "name": item["name"], "unit": item["unit"], "qty": line.qty,
         "price": their_price(party, item, line.qty), "free": free_for(item, line.qty)}
        for line in order.lines for item in [items[line.item_id]]]
    net = sum(times(line["price"], line["qty"]) for line in lines)
    total = net + round_off(net)
    db.execute(
        "INSERT INTO online_orders (id, business_id, party_id, party_ref, name, phone, address, note, lines, total) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (order.id, shop.business_id, party_id, ref, party["name"], party["phone"], party["address"], order.note, json.dumps(lines), total))
    tell(db, shop.business_id, None, "order", "New order from a customer", f"{len(lines)} {'item' if len(lines) == 1 else 'items'} for {rupees(total)}", "online-orders")
    return {"total": total}


# ---- The page behind an account link. Nobody signs in there. ----


@contextmanager
def behind(request: Request, token: str) -> Iterator[tuple[Caller, UUID]]:
    with transaction(request.app.state.pool) as db:
        found = db.execute("SELECT * FROM find_statement_link(%s)", (token,)).fetchone()
        if not found:
            raise HTTPException(404, GONE)
        enter(db, found["business_id"])
        if not db.execute("SELECT link_orders FROM businesses").fetchone()["link_orders"]:
            raise HTTPException(404, "This shop does not take orders here. Please call them.")
        yield look_in(db, found["business_id"]), found["party_id"]


@router.get("/api/statement-link/{token}/goods")
def link_goods(token: Token, request: Request):
    with behind(request, token) as (shop, party_id):
        party, items = goods(shop, party_id)
        last = {row["item_id"]: row["qty"] for row in shop.db.execute(
            "SELECT l.item_id, (array_agg(l.qty ORDER BY d.at DESC))[1] AS qty FROM document_lines l JOIN documents d ON d.id = l.document_id "
            "WHERE d.kind = 'sale' AND d.party_id = %s AND d.at > now() - interval '120 days' AND l.qty > 0 GROUP BY l.item_id", (party_id,))}
        found = []
        for item in items.values():
            one = {key: item[key] for key in ("id", "name", "unit", "mrp", "category", "brand", "pack", "scheme_buy", "scheme_free", "available")}
            one["price"], one["last"] = their_price(party, item, 1000), last.get(item["id"])
            more = item["wholesale_qty"] or 0  # Costs less from this many on.
            one["from"] = {"qty": more, "price": less} if more and (less := their_price(party, item, more)) < one["price"] else None
            found.append(one)
        orders = shop.db.execute(
            f"SELECT o.id, o.at, o.total, {STATE} AS state FROM online_orders o WHERE o.party_id = %s "
            "AND o.at > now() - interval '30 days' ORDER BY o.at DESC LIMIT 20", (party_id,)).fetchall()
    return {"items": found, "orders": orders}


@router.post("/api/statement-link/{token}/orders", status_code=201)
def link_order(token: Token, body: LinkOrder, request: Request):
    with behind(request, token) as (shop, party_id):
        return place(shop, party_id, body)


@router.post("/api/online-orders/{order_id}/sale-order", status_code=201)
def to_sale_order(order_id: UUID, caller: Annotated[Caller, needs("billing.orders.edit")]):
    """Takes the order, and puts it among the customer orders, to be loaded and billed from there."""
    order = unanswered(caller, order_id)
    if not caller.can("billing.online.edit"):
        raise HTTPException(403, "Your role does not allow this")
    if not order["party_id"]:
        raise HTTPException(409, "This order came from someone who is not on your list of customers. Make the bill instead.")
    known = {str(row["id"]) for row in caller.db.execute("SELECT id FROM items WHERE active")}
    lines = [SaleOrderLine(item_id=line["item_id"], qty=line["qty"], price=line["price"], free=line.get("free", 0))
             for line in order["lines"] if line["item_id"] in known]
    if not lines:
        raise HTTPException(409, "None of these items are on sale any more")
    saved = save_order(caller, SaleOrder(
        id=order_id, kind="order", party_id=order["party_id"], phone=order["phone"], address=order["address"],
        note=order["note"], party_ref=order["party_ref"], lines=lines))
    answer(caller, order_id, "taken")
    return saved


# ---- A supplier who uses this app as well ----


class Link(BaseModel):
    link: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]


@router.post("/api/suppliers/{party_id}/link")
def connect(party_id: UUID, body: Link, caller: Annotated[Caller, needs("suppliers.list.edit")]):
    """With the account link that the supplier sent. Both sides must be who the other thinks they are."""
    supplier = find_party(caller, party_id, "supplier")
    token = body.link.split("?")[0].rstrip("/").rsplit("/", 1)[-1]
    found = caller.db.execute("SELECT * FROM find_statement_link(%s)", (token,)).fetchone()
    if not found:
        raise HTTPException(422, "This is not a working account link. Ask the supplier to send it from your account in their shop.")
    if found["business_id"] == caller.business_id:
        raise HTTPException(422, "This link is from your own shop. Ask the supplier for theirs.")
    mine = {one["gstin"] for one in registrations(caller)}
    enter(caller.db, found["business_id"])
    shop = look_in(caller.db, found["business_id"])
    theirs = {one["gstin"] for one in registrations(shop)}
    name = shop.db.execute("SELECT name FROM businesses").fetchone()["name"]
    account = shop.db.execute("SELECT name, gstin FROM parties WHERE id = %s", (found["party_id"],)).fetchone()
    enter(caller.db, caller.business_id)
    limit_to_store(caller.db, caller.store)
    if supplier["gstin"] and theirs and supplier["gstin"] not in theirs:
        raise HTTPException(422, f"This link is from {name}, whose GSTIN is not that of {supplier['name']}")
    if account["gstin"] and mine and account["gstin"] not in mine:
        raise HTTPException(422, f"This link is for the account of {account['name']}, which has another GSTIN than your shop")
    caller.db.execute("DELETE FROM supplier_links WHERE party_id = %s", (party_id,))
    caller.db.execute(
        "INSERT INTO supplier_links (party_id, business_id, token) VALUES (%s, %s, %s)", (party_id, caller.business_id, token))
    return {"name": name}


@router.delete("/api/suppliers/{party_id}/link", status_code=204)
def disconnect(party_id: UUID, caller: Annotated[Caller, needs("suppliers.list.edit")]):
    caller.db.execute("DELETE FROM supplier_links WHERE party_id = %s", (party_id,))


@router.get("/api/suppliers/{party_id}/bills")
def their_bills(party_id: UUID, caller: Annotated[Caller, needs("purchases.bills.edit")]):
    """What the supplier billed to this shop lately, and which of it was entered here."""
    find_party(caller, party_id, "supplier")
    if not caller.db.execute("SELECT 1 FROM supplier_links WHERE party_id = %s", (party_id,)).fetchone():
        return {"linked": False, "name": "", "bills": []}
    with at_supplier(caller, party_id) as (shop, account):
        name = shop.db.execute("SELECT name FROM businesses").fetchone()["name"]
        bills = shop.db.execute(
            "SELECT d.id, d.number, d.at, d.total FROM documents d WHERE d.kind = 'sale' AND d.party_id = %s "
            f"AND d.at > now() - make_interval(days => %s) AND d.total > {documents.TAKEN_OFF} ORDER BY d.at DESC LIMIT 200",
            (account, DAYS)).fetchall()
    with every_store(caller):
        entered = {row["ref"] for row in caller.db.execute(
            "SELECT lower(d.supplier_ref) AS ref FROM documents d WHERE d.kind = 'purchase' AND d.party_id = %s "
            f"AND d.total > {documents.TAKEN_OFF}", (party_id,))}
    return {"linked": True, "name": name, "bills": [one | {"entered": one["number"].lower() in entered} for one in bills]}


@router.get("/api/suppliers/{party_id}/bills/{bill_id}")
def their_bill(party_id: UUID, bill_id: UUID, caller: Annotated[Caller, needs("purchases.bills.edit")]):
    """One of these bills, as it fills in the form for a purchase."""
    supplier = find_party(caller, party_id, "supplier")
    with at_supplier(caller, party_id) as (shop, account):
        bill = documents.load(shop, bill_id, "sale")
        if bill["party_id"] != account:
            raise HTTPException(404, "Not found")
        items = {row["id"]: row for row in shop.db.execute(
            "SELECT id, coalesce(barcode, '') AS barcode, mrp FROM items WHERE id = ANY(%s)", ([line["item_id"] for line in bill["lines"]],))}
    lines = [part for line in bill["lines"] for part in as_bought(line, items[line["item_id"]])]
    found = fill_in(caller, ReadBill(
        is_a_bill=True, supplier_name=supplier["name"], supplier_gstin=supplier["gstin"], number=bill["number"],
        day=f"{bill['at'].astimezone(IST):%Y-%m-%d}", igst=bill["igst"] > 0, lines=lines, total=bill["total"] / 100, unsure=[]), supplier)
    return found


def as_bought(line: dict, item: dict) -> list[FileLine]:
    """A line of a sales bill has its price with GST in it. The buyer enters it before GST, one line for each
    batch, and so that the taxable value comes out to the paisa."""
    batches = line["batches"] or [{"number": "", "expires": None, "mrp": None, "qty": line["qty"] + line["free"]}]
    parts, left = [], line["qty"]
    for batch in batches:
        paid = min(batch["qty"], left)
        left -= paid
        parts.append((batch, paid, batch["qty"] - paid))
    found = []
    values = shares_of(line["taxable"], [paid for _, paid, _ in parts])
    serials = list(line["serials"])
    for (batch, paid, free), taxable in zip(parts, values, strict=True):
        qty, free = (paid, free) if paid else (free, 0)  # A batch of which everything was free.
        if not qty:
            continue
        price = divide(taxable * 1000, qty)
        if times(price, qty) < taxable:
            price += 1
        mrp = item["mrp"] if batch["mrp"] is None else batch["mrp"]
        found.append(FileLine(
            name=line["name"], hsn=line["hsn"] or None, qty=qty / 1000, free_qty=free / 1000 or None, rate_before_tax=price / 100,
            discount_amount=(times(price, qty) - taxable) / 100 or None, gst_percent=line["gst_bp"] / 100, mrp=None if mrp is None else mrp / 100,
            batch=batch["number"] or None, expires=batch["expires"] and batch["expires"].isoformat(), barcode=item["barcode"], their_item=line["item_id"],
            serials=serials if len(parts) == 1 else []))
    return found


def same_goods(caller: Caller, supplier_id: UUID, items: dict[UUID, dict]) -> Callable[[dict[UUID, dict]], dict[UUID, UUID]]:
    """Which of the supplier's goods each of these is: known from a bill, else by the barcode, else by the name.
    The answer takes the supplier's own items, because it is asked while working in their shop."""
    known: dict[UUID, tuple[list, list]] = {}
    for row in caller.db.execute("SELECT item_id, called, their_item FROM supplier_items WHERE supplier_id = %s AND item_id = ANY(%s)", (supplier_id, list(items))):
        ids, names = known.setdefault(row["item_id"], ([], []))
        names.append(row["called"])
        if row["their_item"]:
            ids.append(row["their_item"])

    def match(theirs: dict[UUID, dict]) -> dict[UUID, UUID]:
        barcodes = {one["barcode"]: key for key, one in theirs.items() if one["barcode"]}
        names = {simple(one["name"]): key for key, one in theirs.items()}
        found = {}
        for key, item in items.items():
            ids, called = known.get(key, ([], []))
            for one in (*ids, barcodes.get(item["barcode"]), *(names.get(name) for name in called), names.get(simple(item["name"]))):
                if one in theirs:
                    found[key] = one
                    break
        return found
    return match


@router.post("/api/orders/{order_id}/send")
def send_order(order_id: UUID, caller: Annotated[Caller, needs("purchases.orders.edit")]):
    """Puts a purchase order among the online orders of the supplier's shop. What the supplier's list does not
    have for sure is named in the note, for a person there to read."""
    lock(caller, order_id)
    order = caller.db.execute("SELECT number, supplier_id, note FROM purchase_orders WHERE id = %s", (order_id,)).fetchone()
    if not order:
        raise HTTPException(404, "Not found")
    lines = caller.db.execute(
        "SELECT l.item_id, l.name, l.unit, l.qty, coalesce(i.barcode, '') AS barcode "
        "FROM purchase_order_lines l JOIN items i ON i.id = l.item_id WHERE l.order_id = %s ORDER BY l.line", (order_id,)).fetchall()
    known = same_goods(caller, order["supplier_id"], {line["item_id"]: line for line in lines})
    with at_supplier(caller, order["supplier_id"]) as (shop, account):
        _, items = goods(shop, account)
        match = known(items)
        wanted: dict[UUID, int] = {}
        missing = []
        for line in lines:
            if item := match.get(line["item_id"]):
                wanted[item] = wanted.get(item, 0) + line["qty"]
            else:
                missing.append(line)
        if not wanted:
            raise HTTPException(409, "None of these items were found in the supplier's shop. Send the order on WhatsApp.")
        note = order["note"]
        if missing:
            note += " Also wanted: " + ", ".join(f"{one['name']} × {one['qty'] / 1000:g} {one['unit']}" for one in missing)
        sent = place(shop, account, LinkOrder(
            id=order_id, note=note.strip()[:300], lines=[Wanted(item_id=item, qty=qty) for item, qty in wanted.items()]), order["number"])
    return sent | {"missing": [one["name"] for one in missing]}


@router.get("/api/orders/{order_id}/sent")
def sent_order(order_id: UUID, caller: Annotated[Caller, needs("purchases.orders.view")]):
    """Whether the order can go to the supplier's shop, or what became of it there."""
    order = caller.db.execute("SELECT supplier_id FROM purchase_orders WHERE id = %s", (order_id,)).fetchone()
    if not order:
        raise HTTPException(404, "Not found")
    if not caller.db.execute("SELECT 1 FROM supplier_links WHERE party_id = %s", (order["supplier_id"],)).fetchone():
        return {"linked": False, "state": None, "total": None}
    with at_supplier(caller, order["supplier_id"]) as (shop, account):
        found = shop.db.execute(
            f"SELECT o.total, {STATE} AS state FROM online_orders o WHERE o.id = %s AND o.party_id = %s", (order_id, account)).fetchone()
    return {"linked": True, **(found or {"state": None, "total": None})}
