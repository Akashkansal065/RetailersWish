"""Goods that go back, and corrected amounts, between a supplier and a shop that both use the app.

What the shop sends back waits in the supplier's shop until someone there takes it or refuses it. The
supplier's credit and debit notes fill in the same form in the shop. Neither side writes in the other's
books: each saves its own document, with an ID that comes from the other's, so nothing is entered twice."""

import json
from typing import Annotated
from uuid import UUID, uuid5

from fastapi import APIRouter, HTTPException

from app import documents
from app.core import Caller, every_store, lock, needs
from app.fields import rupees
from app.linked import DAYS, at_supplier, same_goods
from app.parties import find_party
from app.push import tell

router = APIRouter()

Buyer = Annotated[Caller, needs("purchases.bills.edit")]
KINDS = {"sale_return": "goods", "sale_credit": "less", "sale_debit": "more"}


def there(document_id: UUID) -> UUID:
    """The ID of the document that the other shop makes for this one."""
    return uuid5(document_id, "the other shop's side")


def spread(wanted: list[dict], rows: list[dict], what: str) -> list[dict]:
    """Shares what comes back over the lines of a bill, first over those with the same batch. Each wanted one has
    item_id, name, batches, serials and what, and each row has the most it can take under what."""
    left = {row["line"]: row[what] for row in rows}
    found: dict[int, dict] = {}
    for one in wanted:
        amount, serials = one[what], list(one["serials"])
        fitting = [row for row in rows if row["item_id"] == one["item_id"]]
        for row in sorted(fitting, key=lambda row: not one["batches"] & row["batches"]):
            if (part := min(amount, left[row["line"]])) <= 0:
                continue
            into = found.setdefault(row["line"], {"line": row["line"], what: 0, "serials": []})
            into[what] += part
            into["serials"] += serials[:part // 1000]
            serials = serials[part // 1000:]
            amount -= part
            left[row["line"]] -= part
        if amount:
            raise HTTPException(409, f"The bill does not have so much of {one['name']} left. Settle this one by phone.")
    return list(found.values())


def rows_of(document: dict) -> list[dict]:
    """The lines of a bill or a note as spread() wants them. What was free comes back by itself with the rest."""
    return [
        {"line": line["line"], "item_id": line["item_id"], "name": line["name"], "qty": line["qty"] - line["returned"], "amount": line["taxable"],
         "batches": {one["number"].lower() for one in line["batches"]}, "serials": line["serials"]}
        for line in document["lines"] if line["taxable"] or not line["free"]]


def barcodes(caller: Caller, document: dict) -> dict[UUID, dict]:
    ids = [line["item_id"] for line in document["lines"]]
    return {row["id"]: row for row in caller.db.execute("SELECT id, name, coalesce(barcode, '') AS barcode FROM items WHERE id = ANY(%s)", (ids,))}


# ---- The shop sends goods back ----


def sent_back(caller: Caller, return_id: UUID) -> dict:
    return documents.load(caller, return_id, "purchase_return")


def state_of(shop: Caller, return_id: UUID) -> str | None:
    row = shop.db.execute(
        "SELECT CASE WHEN r.refused_at IS NOT NULL THEN 'refused' WHEN d.id IS NOT NULL THEN 'taken' ELSE 'waiting' END AS state "
        "FROM returns_sent r LEFT JOIN documents d ON d.id = r.id WHERE r.id = %s", (there(return_id),)).fetchone()
    return row and row["state"]


@router.get("/api/purchase-returns/{return_id}/sent")
def where_it_is(return_id: UUID, caller: Annotated[Caller, needs("purchases.bills.view")]):
    note = sent_back(caller, return_id)
    if not caller.db.execute("SELECT 1 FROM supplier_links WHERE party_id = %s", (note["party_id"],)).fetchone():
        return {"linked": False, "state": None}
    with at_supplier(caller, note["party_id"]) as (shop, _):
        return {"linked": True, "state": state_of(shop, return_id)}


@router.post("/api/purchase-returns/{return_id}/send", status_code=204)
def send_back(return_id: UUID, caller: Buyer):
    lock(caller, return_id)
    note = sent_back(caller, return_id)
    mine = barcodes(caller, note)
    known = same_goods(caller, note["party_id"], mine)
    with at_supplier(caller, note["party_id"]) as (shop, account):
        if state_of(shop, return_id):
            return
        found = shop.db.execute(
            "SELECT id FROM documents WHERE kind = 'sale' AND party_id = %s AND lower(number) = lower(%s)", (account, note["supplier_ref"])).fetchone()
        if not found:
            raise HTTPException(409, f"The supplier's shop has no bill {note['supplier_ref']} for you. Tell them on WhatsApp.")
        bill = documents.load(shop, found["id"], "sale")
        match = known(barcodes(shop, bill))
        wanted = []
        for row in rows_of(note):
            if row["item_id"] not in match:
                raise HTTPException(409, f"{row['name']} was not found on their bill {bill['number']}. Tell them on WhatsApp.")
            wanted.append(row | {"item_id": match[row["item_id"]]})
        lines = spread([one for one in wanted if one["qty"]], rows_of(bill), "qty")
        if not lines:
            raise HTTPException(409, "There is nothing on this return that the supplier could take back")
        shop.db.execute(
            "INSERT INTO returns_sent (id, business_id, party_id, bill_id, number, note, lines) VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (there(return_id), shop.business_id, account, bill["id"], note["number"], note["note"], json.dumps(lines)))
        name = shop.db.execute("SELECT name FROM parties WHERE id = %s", (account,)).fetchone()["name"]
        tell(shop.db, shop.business_id, bill["store_id"], "order", "A customer sends goods back", f"{name}, {rupees(note['total'])}", "returns")


# ---- The supplier takes them, with the usual form for returns, or not ----


@router.get("/api/returns-sent")
def waiting(caller: Annotated[Caller, needs("billing.returns.view")]):
    return caller.db.execute(
        "SELECT r.id, r.at, r.number, r.note, r.lines, r.bill_id, b.number AS bill, p.name AS party_name FROM returns_sent r "
        "JOIN documents b ON b.id = r.bill_id JOIN parties p ON p.id = r.party_id "
        "WHERE r.refused_at IS NULL AND NOT EXISTS (SELECT FROM documents d WHERE d.id = r.id) ORDER BY r.at LIMIT 200").fetchall()


@router.post("/api/returns-sent/{return_id}/refuse", status_code=204)
def refuse(return_id: UUID, caller: Annotated[Caller, needs("billing.returns.edit")]):
    lock(caller, return_id)
    if caller.db.execute("SELECT 1 FROM documents WHERE id = %s", (return_id,)).fetchone():
        raise HTTPException(409, "These goods were taken back already")
    done = caller.db.execute(
        "UPDATE returns_sent SET refused_at = now(), refused_by = %s WHERE id = %s AND refused_at IS NULL", (caller.user_id, return_id))
    if not done.rowcount:
        raise HTTPException(404, "Not found")


# ---- The supplier's notes, in the shop ----


def their_notes(caller: Caller, party_id: UUID) -> list[dict]:
    with at_supplier(caller, party_id) as (shop, account):
        notes = shop.db.execute(
            "SELECT d.id, d.kind, d.number, d.at, d.total, o.number AS bill, r.number AS ours FROM documents d JOIN documents o ON o.id = d.original_id "
            "LEFT JOIN returns_sent r ON r.id = d.id WHERE d.kind = ANY(%s) AND d.party_id = %s AND d.at > now() - make_interval(days => %s) "
            "ORDER BY d.at DESC LIMIT 200", (list(KINDS), account, DAYS)).fetchall()
    with every_store(caller):
        have = {row["id"] for row in caller.db.execute("SELECT id FROM documents WHERE id = ANY(%s)", ([there(one["id"]) for one in notes],))}
    # What this shop sent back itself is in its books already.
    return [{key: one[key] for key in ("id", "number", "at", "total", "bill")} | {"kind": KINDS[one["kind"]], "entered": bool(one["ours"]) or there(one["id"]) in have}
            for one in notes]


@router.get("/api/suppliers/{party_id}/notes")
def notes(party_id: UUID, caller: Buyer):
    find_party(caller, party_id, "supplier")
    return their_notes(caller, party_id)


@router.get("/api/suppliers/{party_id}/notes/{note_id}")
def their_note(party_id: UUID, note_id: UUID, caller: Buyer):
    """What to fill in on the shop's own purchase, so that it ends up with the same note."""
    find_party(caller, party_id, "supplier")
    with at_supplier(caller, party_id) as (shop, account):
        note = documents.load(shop, note_id, *KINDS)
        if note["party_id"] != account:
            raise HTTPException(404, "Not found")
        theirs = barcodes(shop, note)
    found = caller.db.execute(
        "SELECT id FROM documents WHERE kind = 'purchase' AND party_id = %s AND lower(supplier_ref) = lower(%s) ORDER BY at DESC LIMIT 1",
        (party_id, note["original_number"])).fetchone()
    if not found:
        raise HTTPException(409, f"Enter their bill {note['original_number']} first, in the store that got the goods")
    purchase = documents.load(caller, found["id"], "purchase")
    match = {their: my for my, their in same_goods(caller, party_id, barcodes(caller, purchase))(theirs).items()}
    kind = KINDS[note["kind"]]
    wanted = []
    for line in note["lines"]:
        if line["item_id"] not in match:
            raise HTTPException(409, f"{line['name']} was not found on your purchase {purchase['number']}")
        wanted.append({"item_id": match[line["item_id"]], "name": line["name"], "qty": line["qty"], "amount": line["taxable"],
                       "batches": {one["number"].lower() for one in line["batches"]}, "serials": line["serials"]})
    rows = rows_of(purchase)
    if kind == "more":  # A bill can become dearer by any amount.
        rows = [row | {"amount": 10**12} for row in rows]
    what = "qty" if kind == "goods" else "amount"
    return {"id": there(note_id), "purchase_id": found["id"], "kind": kind, "note": f"Their note {note['number']}",
            "lines": spread([one for one in wanted if one[what]], rows, what)}
