"""Customers and suppliers, what is owed, and payments."""

from datetime import date, datetime
from typing import Annotated
from uuid import UUID, uuid4, uuid5

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from psycopg.errors import ForeignKeyViolation, UniqueViolation
from pydantic import AfterValidator, BaseModel, Field, ValidationError

from app import gstn
from app.core import Caller, every_store, lock, needs, one_store, update
from app.dues import open_bills
from app.fields import Address, City, Gstin, Licence, Name, Note, Phone, Pincode
from app.money import Payment, another_bank, moment, record, reverse_money
from app.sheets import MAX_ROWS, cell, read_file, read_rows

router = APIRouter()

AnyParty = Annotated[Caller, needs("customers.list.edit", "suppliers.list.edit")]


@router.get("/api/gstin-lookup")
def can_look_up(caller: AnyParty):
    """Whether the forms can offer to fill in a name and address from a GSTIN."""
    held = caller.db.execute("SELECT count(*) AS n FROM shop_keys WHERE name IN ('einvoice.username', 'einvoice.password')").fetchone()["n"]
    return {"ready": held == 2 and gstn.ready(caller.db)}


@router.post("/api/gstin-lookup/{gstin}")
def look_up(gstin: Gstin, caller: AnyParty):
    """Asks the government's e-invoice system, with the shop's own login there."""
    try:
        return gstn.look_up(caller, gstin)
    except gstn.Refused as problem:
        raise HTTPException(424, f"The government's system did not answer: {problem}") from None

CreditDays = Annotated[int, Field(ge=0, le=3650)]


def _real_day(text: str) -> str:
    if text:
        date.fromisoformat(f"2028-{text}")  # a leap year
    return text


Birthday = Annotated[str, AfterValidator(_real_day)]  # month and day, such as 08-15
TERMS = ("wholesale", "credit_limit", "credit_days", "price_list_id", "level_id", "member_until")


class NewParty(BaseModel):
    id: UUID
    name: Name
    phone: Phone = ""
    gstin: Gstin | None = None
    address: Address = ""
    city: City = ""
    pincode: Pincode = ""
    drug_licence: Licence = ""
    licence_until: date | None = None
    # What was already owed when the shop started. Negative means an advance.
    opening: Annotated[int, Field(ge=-1_000_000_000_000, le=1_000_000_000_000)] = 0


class NewSupplier(NewParty):
    credit_days: CreditDays | None = None  # when the shop has to pay


class NewCustomer(NewParty):
    wholesale: bool = False
    credit_limit: Annotated[int, Field(ge=0, le=1_000_000_000_000)] | None = None
    credit_days: CreditDays | None = None
    price_list_id: UUID | None = None
    beat_id: UUID | None = None
    birthday: Birthday = ""
    level_id: UUID | None = None
    member_until: date | None = None


class PartyEdit(BaseModel):
    name: Name = None
    phone: Phone = None
    gstin: Gstin | None = None
    address: Address = None
    city: City = None
    pincode: Pincode = None
    drug_licence: Licence = None
    licence_until: date | None = None
    active: bool = None


class SupplierEdit(PartyEdit):
    credit_days: CreditDays | None = None


class CustomerEdit(PartyEdit):
    wholesale: bool = None
    credit_limit: Annotated[int, Field(ge=0, le=1_000_000_000_000)] | None = None
    credit_days: CreditDays | None = None
    price_list_id: UUID | None = None
    beat_id: UUID | None = None
    birthday: Birthday = None
    level_id: UUID | None = None
    member_until: date | None = None


class LetGo(BaseModel):
    id: UUID
    amount: Annotated[int, Field(gt=0, le=1_000_000_000_000)]
    note: Annotated[Note, Field(min_length=1)]


class PartyPayment(Payment):
    id: UUID
    day: date | None = None  # when it was paid, if not today
    account: UUID | None = None  # another bank account than the main one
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
        "  credit_limit, drug_licence, licence_until, credit_days, price_list_id, beat_id, birthday, level_id, member_until, erase_on, erased_at FROM parties WHERE id = %s AND kind = %s",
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
    if isinstance(body, (NewSupplier, SupplierEdit)):
        return
    now = now or dict.fromkeys(TERMS) | {"wholesale": False}
    changed = {
        field for field in TERMS
        if field in body.model_fields_set and getattr(body, field) != now[field]
    }
    if changed and not caller.can("customers.limits.edit"):
        raise HTTPException(403, "Your role does not allow changing prices or credit limits")


def reverse_payment(caller: Caller, party_id: UUID, entry_id: UUID) -> None:
    """Undo a payment in the ledger and in the cash or bank it went to."""
    lock(caller, entry_id)
    entry = caller.db.execute(
        "SELECT e.amount, e.note, e.kind, "
        "       EXISTS (SELECT FROM party_entries r WHERE r.reverses = e.id) AS cancelled "
        "FROM party_entries e WHERE e.id = %s AND e.party_id = %s AND e.kind IN ('payment', 'let_go', 'set_off')",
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
    if not money and entry["kind"] == "payment":
        raise HTTPException(409, "This payment belongs to another store")
    for one in money:
        reverse_money(caller, one)


class SameAs(BaseModel):
    supplier_id: UUID | None


class SetOff(BaseModel):
    id: UUID


Both = Annotated[Caller, needs("customers.payments.edit")]


def may_do_both(caller: Caller) -> None:
    if not caller.can("suppliers.payments.edit"):
        raise HTTPException(403, "This changes a supplier's dues as well, and your role does not allow that")


@router.put("/api/customers/{party_id}/same-as", status_code=204)
def same_as(party_id: UUID, body: SameAs, caller: Both):
    may_do_both(caller)
    find_party(caller, party_id, "customer")
    if body.supplier_id:
        find_party(caller, body.supplier_id, "supplier")
    try:
        caller.db.execute("UPDATE parties SET same_as = %s WHERE id = %s", (body.supplier_id, party_id))
    except UniqueViolation:
        raise HTTPException(409, "This supplier already belongs to another customer") from None


@router.post("/api/customers/{party_id}/set-off", status_code=204)
def set_off(party_id: UUID, body: SetOff, caller: Both):
    """Takes the smaller of the two balances off both, so that only the difference has to be paid."""
    may_do_both(caller)
    find_party(caller, party_id, "customer")
    supplier = caller.db.execute("SELECT same_as FROM parties WHERE id = %s", (party_id,)).fetchone()["same_as"]
    lock(caller, body.id)
    if caller.db.execute("SELECT 1 FROM party_entries WHERE id = %s", (body.id,)).fetchone():
        return
    if not supplier:
        raise HTTPException(409, "Choose which supplier this customer is first")
    for one in sorted((party_id, supplier)):
        lock(caller, one)
    owed = {row["party_id"]: row["amount"] for row in caller.db.execute(
        "SELECT party_id, sum(amount)::bigint AS amount FROM party_entries WHERE party_id = ANY(%s) GROUP BY party_id",
        ([party_id, supplier],))}
    amount = min(owed.get(party_id, 0), owed.get(supplier, 0))
    if amount <= 0:
        raise HTTPException(409, "Only when each side owes the other something")
    add_entry(caller, party_id, -amount, "set_off", id=body.id, note="Set off against what the shop owes")
    add_entry(caller, supplier, -amount, "set_off", id=uuid5(body.id, "other"), note="Set off against what they owe")


def insert_party(caller: Caller, kind: str, party: NewParty) -> None:
    values = party.model_dump(exclude={"opening"}) | {"business_id": caller.business_id, "kind": kind}
    caller.db.execute(
        f"INSERT INTO parties ({', '.join(values)}) VALUES ({', '.join(['%s'] * len(values))})",
        list(values.values()),
    )
    if party.opening:
        add_entry(caller, party.id, party.opening, "opening")


def add_routes(kind: str) -> None:
    """The same routes for customers and for suppliers, each with its own permissions."""
    path, feature = f"/api/{kind}s", f"{kind}s"
    view = Annotated[Caller, needs(f"{feature}.list.view")]
    edit = Annotated[Caller, needs(f"{feature}.list.edit")]
    pay = Annotated[Caller, needs(f"{feature}.payments.edit")]
    new, change_of = (NewCustomer, CustomerEdit) if kind == "customer" else (NewSupplier, SupplierEdit)
    money_sign = 1 if kind == "customer" else -1

    @router.get(path, name=f"{feature}")
    def listing(caller: view):
        return caller.db.execute(
            "SELECT p.id, p.erase_on, p.name, p.phone, p.gstin, p.address, p.city, p.pincode, p.active, p.wholesale, "
            "       p.credit_limit, p.drug_licence, p.licence_until, p.credit_days, p.price_list_id, p.beat_id, p.birthday, p.level_id, p.member_until, "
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
        try:
            insert_party(caller, kind, body)
        except ForeignKeyViolation:
            raise HTTPException(404, "No such beat, price list or member level") from None
        return {"id": body.id}

    @router.post(path + "/import", name=f"import {feature}")
    async def bring(request: Request, caller: edit, save: bool = False):
        return await run_in_threadpool(import_parties, caller, kind, await read_file(request), save)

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
            raise HTTPException(404, "No such beat, price list or member level") from None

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
            party["open"] = open_bills(caller.db, party_id)
            # The same person on the other side, and what the shop owes them or gets from them there.
            party["other"] = caller.db.execute(
                "SELECT o.id, o.name, coalesce((SELECT sum(amount) FROM party_entries e WHERE e.party_id = o.id), 0)::bigint AS balance "
                "FROM parties p JOIN parties o ON o.id = p.same_as OR o.same_as = p.id WHERE p.id = %s", (party_id,)).fetchone()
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
        another_bank(caller, body.account, body.method)
        when = moment(caller, body.day, body.method)
        add_entry(caller, party_id, -body.amount, "payment", id=body.id, note=body.note, **when)
        record(
            caller, one_store(caller), body.method, money_sign * body.amount, f"{kind}_payment",
            note=body.note, party_entry_id=body.id, account=body.account, **when,
        )

    @router.post(path + "/{party_id}/let-go", status_code=204, name=f"let go of {kind} dues")
    def let_go(party_id: UUID, body: LetGo, caller: pay):
        """What will never be paid, such as the last few rupees or a bad debt. It is an expense of
        the shop, or for a supplier less expense. The GST of the bills stays as it is."""
        find_party(caller, party_id, kind)
        lock(caller, body.id)
        if caller.db.execute("SELECT 1 FROM party_entries WHERE id = %s", (body.id,)).fetchone():
            return
        lock(caller, party_id)
        balance = caller.db.execute(
            "SELECT coalesce(sum(amount), 0)::bigint AS n FROM party_entries WHERE party_id = %s", (party_id,)).fetchone()["n"]
        if body.amount > balance:
            raise HTTPException(422, "This is more than what is owed")
        most = caller.db.execute("SELECT let_go_limit AS n FROM businesses").fetchone()["n"]
        if kind == "customer" and body.amount > most and not caller.can("customers.limits.edit"):
            raise HTTPException(403, f"Your role may let go of up to ₹{most / 100:.2f}")
        add_entry(caller, party_id, -body.amount, "let_go", id=body.id, note=body.note)

    @router.post(path + "/{party_id}/payments/{entry_id}/cancel", status_code=204,
                 name=f"cancel {kind} payment")
    def cancel_payment(party_id: UUID, entry_id: UUID, caller: pay):
        find_party(caller, party_id, kind)
        entry = caller.db.execute("SELECT kind FROM party_entries WHERE id = %s", (entry_id,)).fetchone()
        if caller.db.execute("SELECT 1 FROM cheques WHERE id = %s", (entry_id,)).fetchone():
            raise HTTPException(409, "This was paid by cheque. Say under Cheques that it bounced.")
        if entry and entry["kind"] == "set_off":
            if kind == "supplier":
                raise HTTPException(409, "Cancel this on the customer's page. It changes both sides.")
            may_do_both(caller)
            other = caller.db.execute("SELECT party_id FROM party_entries WHERE id = %s", (uuid5(entry_id, "other"),)).fetchone()
            reverse_payment(caller, other["party_id"], uuid5(entry_id, "other"))
        reverse_payment(caller, party_id, entry_id)


# ---- Import ----

COLUMNS = {
    "name": "name", "customer": "name", "customer name": "name", "supplier": "name",
    "supplier name": "name", "party name": "name", "phone": "phone", "mobile": "phone",
    "phone number": "phone", "mobile number": "phone", "gstin": "gstin", "gst number": "gstin",
    "address": "address", "town": "city", "city": "city", "pin code": "pincode", "pincode": "pincode",
    "opening due": "opening", "opening balance": "opening", "due": "opening", "balance": "opening",
    "drug licence": "drug_licence", "credit limit": "credit_limit", "pays within (days)": "credit_days",
    "credit days": "credit_days",
}
SCALE = {"opening": 100, "credit_limit": 100, "credit_days": 1}


def import_parties(caller: Caller, kind: str, data: bytes, save: bool) -> dict:
    return import_table(caller, kind, read_rows(data), save)


def import_table(caller: Caller, kind: str, rows: list[tuple], save: bool, first_row: int = 2, leave_out: bool = False) -> dict:
    """Check a list, and save it only when every row is good, unless the others may be left out. A row is
    someone the shop already has when the phone, the GSTIN or, without those, the name is the same."""
    new_kind, change_of = (NewCustomer, CustomerEdit) if kind == "customer" else (NewSupplier, SupplierEdit)
    header = [str(value or "").strip().lower() for value in (rows[0] if rows else [])]
    fields = [field if (field := COLUMNS.get(title)) in new_kind.model_fields else None for title in header]
    if "name" not in fields:
        raise HTTPException(422, "The first row must have the column Name")
    if len(rows) > MAX_ROWS + 1:
        raise HTTPException(422, f"Import up to {MAX_ROWS:,} rows at a time")
    if {"credit_limit", "credit_days"} & set(fields) and not caller.can("customers.limits.edit"):
        raise HTTPException(403, "Your role does not allow changing prices or credit limits")

    lock(caller, f"{kind} import")
    known: dict[tuple, UUID] = {}
    nameless = {}  # people who can only be told apart by their name
    for row in caller.db.execute(
        "SELECT id, name, phone, gstin FROM parties WHERE kind = %s ORDER BY active", (kind,)
    ):
        for key in keys_of(row["name"], row["phone"], row["gstin"]):
            known[key] = row["id"]
        nameless[row["name"].lower()] = row["id"]
    seen, errors, new, changed = {}, [], [], []
    for number, row in enumerate(rows[1:], start=first_row):
        values = {
            field: value for field, value in zip(fields, row, strict=False)
            if field and value is not None and str(value).strip()
        }
        if not values:
            continue
        try:
            party = new_kind(
                id=uuid4(), **{field: cell(field, value, SCALE) for field, value in values.items()}
            )
        except ValidationError as error:
            first = error.errors()[0]
            errors.append({"row": number, "problem": f"{first['loc'][0]}: {first['msg']}"})
            continue
        except ValueError as error:
            errors.append({"row": number, "problem": str(error)})
            continue
        keys = keys_of(party.name, party.phone, party.gstin)
        if repeat := next((seen[key] for key in keys if key in seen), None):
            errors.append({"row": number, "problem": f"Same phone, GSTIN or name as row {repeat}"})
            continue
        seen.update(dict.fromkeys(keys, number))
        matches = {known[key] for key in keys if key in known}
        if not matches and not party.phone and not party.gstin and party.name.lower() in nameless:
            matches = {nameless[party.name.lower()]}
        if len(matches) > 1:
            errors.append({"row": number, "problem": "The phone and the GSTIN belong to two different people"})
        elif matches:
            changed.append((matches.pop(), party))
        else:
            new.append(party)

    result = {"new": len(new), "changed": len(changed), "errors": errors[:100], "wrong": len(errors), "saved": False,
              # What is already owed is only for new people. For the others it would count twice.
              "opening": sum(party.opening for party in new),
              "skipped": sum(1 for _, party in changed if party.opening)}
    if save and (leave_out or not errors):
        for party in new:
            insert_party(caller, kind, party)
        for party_id, party in changed:
            sent = party.model_dump(include=party.model_fields_set - {"opening", "id"})
            update(caller, "parties", party_id, change_of(**sent))
        result["saved"] = True
    return result


def keys_of(name: str, phone: str, gstin: str | None) -> set[tuple]:
    keys = set()
    if digits := "".join(filter(str.isdigit, phone))[-10:]:
        keys.add(("phone", digits))
    if gstin:
        keys.add(("gstin", gstin))
    return keys or {("name", name.lower())}


add_routes("customer")
add_routes("supplier")
