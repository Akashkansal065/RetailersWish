"""Customers and suppliers, what is owed, and payments."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException
from psycopg.errors import ForeignKeyViolation
from pydantic import BaseModel, Field

from app.core import Caller, every_store, lock, needs, one_store, update
from app.fields import Address, City, Gstin, Licence, Name, Note, Phone, Pincode
from app.money import Payment, record, reverse_money

router = APIRouter()

CreditDays = Annotated[int, Field(ge=0, le=3650)]


class NewParty(BaseModel):
    id: UUID
    name: Name
    phone: Phone = ""
    gstin: Gstin | None = None
    address: Address = ""
    city: City = ""
    pincode: Pincode = ""
    drug_licence: Licence = ""
    # What was already owed when the shop started. Negative means an advance.
    opening: Annotated[int, Field(ge=-1_000_000_000_000, le=1_000_000_000_000)] = 0


class NewCustomer(NewParty):
    wholesale: bool = False
    credit_limit: Annotated[int, Field(ge=0, le=1_000_000_000_000)] | None = None
    credit_days: CreditDays | None = None
    price_list_id: UUID | None = None
    beat_id: UUID | None = None


class PartyEdit(BaseModel):
    name: Name = None
    phone: Phone = None
    gstin: Gstin | None = None
    address: Address = None
    city: City = None
    pincode: Pincode = None
    drug_licence: Licence = None
    active: bool = None


class CustomerEdit(PartyEdit):
    wholesale: bool = None
    credit_limit: Annotated[int, Field(ge=0, le=1_000_000_000_000)] | None = None
    credit_days: CreditDays | None = None
    price_list_id: UUID | None = None
    beat_id: UUID | None = None


class PartyPayment(Payment):
    id: UUID
    note: Note = ""


def add_entry(caller: Caller, party_id: UUID, amount: int, kind: str, **more) -> UUID:
    values = {
        "business_id": caller.business_id, "user_id": caller.user_id, "party_id": party_id,
        "amount": amount, "kind": kind, **more,
    }
    return caller.db.execute(
        f"INSERT INTO party_entries ({', '.join(values)}) "
        f"VALUES ({', '.join(['%s'] * len(values))}) RETURNING id", list(values.values()),
    ).fetchone()["id"]


def find_party(caller: Caller, party_id: UUID, kind: str) -> dict:
    party = caller.db.execute(
        "SELECT id, name, phone, gstin, address, city, pincode, active, wholesale, "
        "  credit_limit, drug_licence, credit_days, price_list_id, beat_id, erase_on, erased_at FROM parties WHERE id = %s AND kind = %s",
        (party_id, kind),
    ).fetchone()
    if not party:
        raise HTTPException(404, f"No such {kind}")
    return party


def ledger_entries(caller: Caller, party_id: UUID, before: datetime | None) -> list[dict]:
    return caller.db.execute(
        "SELECT e.id, e.at, e.kind, e.amount, e.note, u.name AS by, d.number, "
        "       d.kind AS document_kind, d.total AS document_total, "
        "       (SELECT method FROM money_entries m WHERE m.party_entry_id = e.id LIMIT 1) AS method, "
        "       EXISTS (SELECT FROM party_entries r WHERE r.reverses = e.id) AS cancelled "
        "FROM party_entries e JOIN users u ON u.id = e.user_id "
        "LEFT JOIN documents d ON d.id = e.document_id "
        "WHERE e.party_id = %(party)s "
        "  AND (%(before)s::timestamptz IS NULL OR e.at < %(before)s) "
        "ORDER BY e.at DESC LIMIT 500", {"party": party_id, "before": before},
    ).fetchall()


def check_terms(caller: Caller, body: BaseModel, now: dict | None = None) -> None:
    """Wholesale prices and credit limits are for people who may decide them."""
    now = now or {"wholesale": False, "credit_limit": None, "credit_days": None, "price_list_id": None}
    changed = {
        field for field in ("wholesale", "credit_limit", "credit_days", "price_list_id")
        if field in body.model_fields_set and getattr(body, field) != now[field]
    }
    if changed and not caller.can("customers.limits.edit"):
        raise HTTPException(403, "Your role does not allow changing prices or credit limits")


def reverse_payment(caller: Caller, party_id: UUID, entry_id: UUID) -> None:
    """Undo a payment in the ledger and in the cash or bank it went to."""
    lock(caller, entry_id)
    entry = caller.db.execute(
        "SELECT e.amount, e.note, "
        "       EXISTS (SELECT FROM party_entries r WHERE r.reverses = e.id) AS cancelled "
        "FROM party_entries e WHERE e.id = %s AND e.party_id = %s AND e.kind = 'payment'",
        (entry_id, party_id),
    ).fetchone()
    if not entry:
        raise HTTPException(404, "Not found")
    if entry["cancelled"]:
        return
    add_entry(
        caller, party_id, -entry["amount"], "reversal", reverses=entry_id,
        note=f"Cancels: {entry['note']}"[:300],
    )
    money = caller.db.execute(
        "SELECT * FROM money_entries WHERE party_entry_id = %s", (entry_id,)
    ).fetchall()
    if not money:
        raise HTTPException(409, "This payment belongs to another store")
    for one in money:
        reverse_money(caller, one)


def add_routes(kind: str) -> None:
    """The same routes for customers and for suppliers, each with its own permissions."""
    path, feature = f"/api/{kind}s", f"{kind}s"
    view = Annotated[Caller, needs(f"{feature}.list.view")]
    edit = Annotated[Caller, needs(f"{feature}.list.edit")]
    pay = Annotated[Caller, needs(f"{feature}.payments.edit")]
    new, change_of = (NewCustomer, CustomerEdit) if kind == "customer" else (NewParty, PartyEdit)
    money_sign = 1 if kind == "customer" else -1

    @router.get(path, name=f"{feature}")
    def listing(caller: view):
        return caller.db.execute(
            "SELECT p.id, p.erase_on, p.name, p.phone, p.gstin, p.address, p.city, p.pincode, p.active, p.wholesale, "
            "       p.credit_limit, p.drug_licence, p.credit_days, p.price_list_id, p.beat_id, "
            "       coalesce(e.balance, 0)::bigint AS balance, "
            "       coalesce(q.points, 0)::bigint AS points, "
            "       (SELECT c.given FROM consents c WHERE c.party_id = p.id ORDER BY c.seq DESC LIMIT 1) AS offers "
            "FROM parties p LEFT JOIN ("
            "  SELECT party_id, sum(amount) AS balance FROM party_entries GROUP BY party_id"
            ") e ON e.party_id = p.id LEFT JOIN ("
            "  SELECT party_id, sum(points) AS points FROM point_entries GROUP BY party_id"
            ") q ON q.party_id = p.id WHERE p.kind = %s ORDER BY p.name", (kind,),
        ).fetchall()

    @router.post(path, status_code=201, name=f"add {kind}")
    def add(body: new, caller: edit):
        check_terms(caller, body)
        lock(caller, body.id)
        if caller.db.execute("SELECT 1 FROM parties WHERE id = %s", (body.id,)).fetchone():
            return {"id": body.id}
        values = body.model_dump(exclude={"opening"}) | {"business_id": caller.business_id, "kind": kind}
        try:
            caller.db.execute(
                f"INSERT INTO parties ({', '.join(values)}) "
                f"VALUES ({', '.join(['%s'] * len(values))})", list(values.values()),
            )
        except ForeignKeyViolation:
            raise HTTPException(404, "No such beat or price list") from None
        if body.opening:
            add_entry(caller, body.id, body.opening, "opening")
        return {"id": body.id}

    @router.patch(path + "/{party_id}", status_code=204, name=f"edit {kind}")
    def change(party_id: UUID, body: change_of, caller: edit):
        party = find_party(caller, party_id, kind)
        if party["erased_at"]:
            raise HTTPException(404, "This record was erased")
        if body.active and party["erase_on"]:
            raise HTTPException(409, "This record waits to be erased. Choose \"Keep\" under Privacy, People's requests.")
        check_terms(caller, body, party)
        try:
            update(caller, "parties", party_id, body)
        except ForeignKeyViolation:
            raise HTTPException(404, "No such beat or price list") from None

    @router.get(path + "/{party_id}", name=f"{kind} ledger")
    def ledger(party_id: UUID, caller: view, before: datetime | None = None):
        party = find_party(caller, party_id, kind)
        party["points"] = caller.db.execute(
            "SELECT coalesce(sum(points), 0)::bigint AS n FROM point_entries WHERE party_id = %s",
            (party_id,),
        ).fetchone()["n"]
        party["balance"] = caller.db.execute(
            "SELECT coalesce(sum(amount), 0)::bigint AS n FROM party_entries WHERE party_id = %s",
            (party_id,),
        ).fetchone()["n"]
        # Dues belong to the whole business, so the ledger shows every store's entries.
        with every_store(caller):
            party["entries"] = ledger_entries(caller, party_id, before)
        return party

    @router.post(path + "/{party_id}/payments", status_code=204, name=f"{kind} payment")
    def add_payment(party_id: UUID, body: PartyPayment, caller: pay):
        find_party(caller, party_id, kind)
        lock(caller, body.id)
        old = caller.db.execute(
            "SELECT party_id, amount FROM party_entries WHERE id = %s", (body.id,)
        ).fetchone()
        if old:
            if old != {"party_id": party_id, "amount": -body.amount}:
                raise HTTPException(409, "Something different was already saved with this ID")
            return
        add_entry(caller, party_id, -body.amount, "payment", id=body.id, note=body.note)
        record(
            caller, one_store(caller), body.method, money_sign * body.amount, f"{kind}_payment",
            note=body.note, party_entry_id=body.id,
        )

    @router.post(path + "/{party_id}/payments/{entry_id}/cancel", status_code=204,
                 name=f"cancel {kind} payment")
    def cancel_payment(party_id: UUID, entry_id: UUID, caller: pay):
        find_party(caller, party_id, kind)
        reverse_payment(caller, party_id, entry_id)


add_routes("customer")
add_routes("supplier")
