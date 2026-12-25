"""Beats, and what salespeople do on them: take orders, note visits and collect money.

A salesperson whose sign-in is linked to them sees only the customers of their own beats.
Money they collect waits until the office has it in hand. Only then does it reach the
customer's account and the shop's cash.
"""

from datetime import UTC, date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from psycopg.errors import ForeignKeyViolation, UniqueViolation
from pydantic import AfterValidator, BaseModel, Field

from app import cheques
from app.core import Caller, between, lock, needs, one_store, today, update
from app.dues import LIMIT, OVERDUE
from app.fields import MAX_AMOUNT, Name, Note, Qty
from app.money import record
from app.offers import free_for, price_for
from app.parties import add_entry
from app.price_lists import price_lists
from app.sale_orders import SaleOrder, SaleOrderLine, save_order

router = APIRouter()

Go = Annotated[Caller, needs("field.orders.edit")]
See = Annotated[Caller, needs("field.beats.view")]
Edit = Annotated[Caller, needs("field.beats.edit")]


# ---- Beats ----


Days = Annotated[
    list[Annotated[int, Field(ge=1, le=7)]], AfterValidator(lambda days: sorted(set(days)))
]


class NewBeat(BaseModel):
    id: UUID
    name: Name
    days: Days = []  # Monday is 1.
    salesperson_id: UUID | None = None


class BeatEdit(BaseModel):
    name: Name = None
    days: Days = None
    salesperson_id: UUID | None = None
    active: bool = None


@router.get("/api/beats")
def beats(caller: Annotated[Caller, needs("field.beats.view", "customers.list.view")]):
    return caller.db.execute(
        "SELECT b.id, b.name, b.days, b.salesperson_id, s.name AS salesperson, b.active, "
        "  (SELECT count(*) FROM parties p WHERE p.beat_id = b.id AND p.active) AS customers "
        "FROM beats b LEFT JOIN salespeople s ON s.id = b.salesperson_id ORDER BY b.name"
    ).fetchall()


@router.post("/api/beats", status_code=204)
def add_beat(body: NewBeat, caller: Edit):
    lock(caller, body.id)
    if caller.db.execute("SELECT 1 FROM beats WHERE id = %s", (body.id,)).fetchone():
        return
    try:
        caller.db.execute(
            "INSERT INTO beats (id, business_id, name, days, salesperson_id) VALUES (%s, %s, %s, %s, %s)",
            (body.id, caller.business_id, body.name, body.days, body.salesperson_id),
        )
    except UniqueViolation:
        raise HTTPException(409, "Another beat has this name") from None
    except ForeignKeyViolation:
        raise HTTPException(404, "No such salesperson") from None


@router.patch("/api/beats/{beat_id}", status_code=204)
def edit_beat(beat_id: UUID, body: BeatEdit, caller: Edit):
    try:
        update(caller, "beats", beat_id, body)
    except UniqueViolation:
        raise HTTPException(409, "Another beat has this name") from None
    except ForeignKeyViolation:
        raise HTTPException(404, "No such salesperson") from None


# ---- On the beat ----


def salesperson_of(caller: Caller) -> UUID | None:
    """Who is out selling. Someone who may see every beat needs no link."""
    found = caller.db.execute(
        "SELECT id FROM salespeople WHERE user_id = %s AND active", (caller.user_id,)
    ).fetchone()
    if not found and not caller.can("field.beats.view"):
        raise HTTPException(
            409, "Your sign-in is not linked to a salesperson yet. Ask the owner to do it "
            "under Settings, Salespeople.",
        )
    return found["id"] if found else None


# Beats that this person may work on.
OWN = "(b.active AND (%(all)s OR b.salesperson_id = %(me)s))"


def whose(caller: Caller) -> dict:
    return {"me": salesperson_of(caller), "all": caller.can("field.beats.view")}


@router.get("/api/field")
def my_beats(caller: Go):
    """Everything a phone keeps for a day outside, also without internet."""
    me = whose(caller)
    stock = caller.can("stock.levels.view")
    lists = {str(one["id"]): one for one in price_lists(caller, active_only=True)}
    customers = caller.db.execute(
        "SELECT p.id, p.name, p.phone, p.address, p.city, p.beat_id, p.wholesale, p.price_list_id, "
        f"  {LIMIT} AS credit_limit, coalesce((SELECT sum(amount) FROM party_entries e WHERE e.party_id = p.id), 0)"
        f"   ::bigint AS balance, {OVERDUE} AS overdue, "
        "  coalesce((SELECT sum(c.amount) FROM field_collections c WHERE c.party_id = p.id AND NOT EXISTS "
        "    (SELECT FROM field_collection_ends e WHERE e.collection_id = c.id)), 0)::bigint AS collected, "
        "  (SELECT max(at) FROM field_visits v WHERE v.party_id = p.id) AS last_visit "
        f"FROM parties p JOIN beats b ON b.id = p.beat_id WHERE {OWN} AND p.active "
        "  AND p.kind = 'customer' ORDER BY p.name", me,
    ).fetchall()
    used = {str(one["price_list_id"]) for one in customers}
    return {
        "beats": caller.db.execute(
            f"SELECT b.id, b.name, b.days FROM beats b WHERE {OWN} ORDER BY b.name", me
        ).fetchall(),
        "customers": customers,
        "price_lists": [one for key, one in lists.items() if key in used],
        "items": caller.db.execute(
            "SELECT i.id, i.name, i.barcode, i.unit, i.price, i.mrp, i.wholesale_price, i.wholesale_qty, "
            "  i.brand, i.category, i.salt, i.case_size, i.scheme_buy, i.scheme_free, i.pack "
            + (", coalesce((SELECT sum(qty) FROM stock_totals m WHERE m.item_id = i.id), 0)::bigint AS stock "
               if stock else "")
            + "FROM items i WHERE i.active AND NOT i.is_service ORDER BY i.name"
        ).fetchall(),
    }


def my_customer(caller: Caller, party_id: UUID) -> dict:
    """The customer, when they are on one of this person's beats."""
    me = whose(caller)
    found = caller.db.execute(
        "SELECT p.id, p.wholesale, p.price_list_id FROM parties p JOIN beats b ON b.id = p.beat_id "
        f"WHERE p.id = %(party)s AND p.kind = 'customer' AND {OWN}", me | {"party": party_id},
    ).fetchone()
    if not found:
        raise HTTPException(404, "This customer is not on your beat")
    return found | {"salesperson": me["me"]}


@router.get("/api/field/customers/{party_id}")
def last_goods(party_id: UUID, caller: Go):
    """What this customer bought in the last bills, to order again."""
    my_customer(caller, party_id)
    return caller.db.execute(
        "SELECT l.item_id, max(l.name) AS name, max(d.at) AS at, "
        "  (array_agg(l.qty ORDER BY d.at DESC))[1] AS qty "
        "FROM document_lines l JOIN documents d ON d.id = l.document_id "
        "WHERE d.kind = 'sale' AND d.party_id = %s AND d.at > now() - interval '120 days' "
        "GROUP BY l.item_id ORDER BY max(d.at) DESC LIMIT 100", (party_id,),
    ).fetchall()


class Spot(BaseModel):
    """Where the phone was. The shop has to turn this on, and the browser asks the person."""

    lat: Annotated[float, Field(ge=-90, le=90)]
    lng: Annotated[float, Field(ge=-180, le=180)]
    within: Annotated[int, Field(ge=0, le=1_000_000)]  # metres


def spot(caller: Caller, body: BaseModel) -> dict:
    on = caller.db.execute("SELECT visit_places FROM businesses").fetchone()["visit_places"]
    return body.spot.model_dump() if on and body.spot else {}


class Wanted(BaseModel):
    item_id: UUID
    qty: Qty


class FieldOrder(BaseModel):
    id: UUID
    party_id: UUID
    due: date | None = None
    note: Note = ""
    lines: Annotated[list[Wanted], Field(min_length=1, max_length=500)]
    spot: Spot | None = None


@router.post("/api/field/orders", status_code=201)
def take_order(body: FieldOrder, caller: Go):
    """The prices are the shop's own for this customer, never what the phone says."""
    customer = my_customer(caller, body.party_id)
    lock(caller, body.id)
    done = caller.db.execute(
        "SELECT id, number FROM sale_orders WHERE id = %s AND party_id = %s", (body.id, body.party_id)
    ).fetchone()
    if done:
        return done
    items = {row["id"]: row for row in caller.db.execute(
        "SELECT id, price, wholesale_price, wholesale_qty, scheme_buy, scheme_free FROM items "
        "WHERE active AND id = ANY(%s)", ([line.item_id for line in body.lines],),
    )}
    if any(line.item_id not in items for line in body.lines):
        raise HTTPException(422, "Something on this order is no longer sold")
    price_list = next((
        one for one in price_lists(caller, True) if one["id"] == customer["price_list_id"]
    ), None)
    lines = []
    for line in body.lines:
        item = items[line.item_id]
        price, _ = price_for(item, line.qty, item["price"], customer["wholesale"], price_list)
        lines.append(SaleOrderLine(
            item_id=line.item_id, qty=line.qty, price=price, free=free_for(item, line.qty)
        ))
    saved = save_order(caller, SaleOrder(
        id=body.id, kind="order", party_id=body.party_id, due=body.due, note=body.note, lines=lines,
        salesperson_id=customer["salesperson"],
    ))
    add_visit(caller, body.id, customer, "order", order_id=body.id, **spot(caller, body))
    return saved


def add_visit(caller: Caller, visit_id: UUID, customer: dict, result: str, **more) -> None:
    values = {
        "id": visit_id, "business_id": caller.business_id, "party_id": customer["id"],
        "salesperson_id": customer["salesperson"], "result": result, "user_id": caller.user_id, **more,
    }
    caller.db.execute(
        f"INSERT INTO field_visits ({', '.join(values)}) VALUES ({', '.join(['%s'] * len(values))}) "
        "ON CONFLICT (id) DO NOTHING", list(values.values()),
    )


class Visit(BaseModel):
    id: UUID
    party_id: UUID
    result: Literal["no_order", "closed"]
    note: Note = ""
    spot: Spot | None = None


@router.post("/api/field/visits", status_code=204)
def note_visit(body: Visit, caller: Go):
    add_visit(caller, body.id, my_customer(caller, body.party_id), body.result, note=body.note, **spot(caller, body))


@router.get("/api/visits")
def visits(start: date, end: date, caller: See):
    """Everyone's visits, with what each order was worth."""
    return caller.db.execute(
        "SELECT v.id, v.at, v.result, v.note, v.lat, v.lng, v.within, p.name AS customer, coalesce(b.name, '') AS beat, "
        "  coalesce(s.name, u.name) AS salesperson, o.number, coalesce(o.total, 0) AS total "
        "FROM field_visits v JOIN parties p ON p.id = v.party_id JOIN users u ON u.id = v.user_id "
        "LEFT JOIN beats b ON b.id = p.beat_id LEFT JOIN salespeople s ON s.id = v.salesperson_id "
        "LEFT JOIN sale_orders o ON o.id = v.order_id "
        "WHERE v.at >= %s AND v.at < %s ORDER BY v.at DESC", between(start, end),
    ).fetchall()


# ---- Money collected outside ----


class Collection(BaseModel):
    id: UUID
    party_id: UUID
    method: Literal["cash", "upi", "cheque"]
    amount: Annotated[int, Field(gt=0, le=MAX_AMOUNT)]
    reference: Annotated[str, Field(max_length=60)] = ""
    cheque_date: date | None = None
    note: Note = ""


@router.post("/api/field/collections", status_code=204)
def collect(body: Collection, caller: Go):
    customer = my_customer(caller, body.party_id)
    if body.method == "cheque" and not (body.reference.strip() and body.cheque_date):
        raise HTTPException(422, "Enter the cheque's number and date")
    values = body.model_dump() | {
        "business_id": caller.business_id, "salesperson_id": customer["salesperson"],
        "user_id": caller.user_id,
    }
    caller.db.execute(
        f"INSERT INTO field_collections ({', '.join(values)}) "
        f"VALUES ({', '.join(['%s'] * len(values))}) ON CONFLICT (id) DO NOTHING", list(values.values()),
    )


COLLECTIONS = (
    "SELECT c.id, c.at, c.party_id, p.name AS customer, coalesce(s.name, u.name) AS salesperson, "
    "  c.method, c.amount, c.reference, c.cheque_date, c.note, coalesce(e.kind, 'waiting') AS state, "
    "  e.at AS ended_at, coalesce(e.note, '') AS ended_note "
    "FROM field_collections c JOIN parties p ON p.id = c.party_id JOIN users u ON u.id = c.user_id "
    "LEFT JOIN salespeople s ON s.id = c.salesperson_id "
    "LEFT JOIN field_collection_ends e ON e.collection_id = c.id "
)


@router.get("/api/collections")
def collections(
    start: date, end: date, caller: Annotated[Caller, needs("field.collections.view")]
):
    """What still has to be handed over, and everything of this period."""
    return caller.db.execute(
        COLLECTIONS + "WHERE e.kind IS NULL OR (c.at >= %s AND c.at < %s) "
        "ORDER BY e.kind IS NULL DESC, c.at DESC", between(start, end),
    ).fetchall()


class End(BaseModel):
    kind: Literal["received", "declined"]
    note: Note = ""


@router.post("/api/collections/{collection_id}/end", status_code=204)
def end_collection(
    collection_id: UUID, body: End, caller: Annotated[Caller, needs("field.collections.edit")]
):
    """The office has the money, or it never came. A cheque counts as money in the bank."""
    lock(caller, collection_id)
    found = caller.db.execute(COLLECTIONS + "WHERE c.id = %s", (collection_id,)).fetchone()
    if not found:
        raise HTTPException(404, "No such collection")
    if found["state"] == body.kind:
        return
    if found["state"] != "waiting":
        raise HTTPException(409, "This was already settled")
    caller.db.execute(
        "INSERT INTO field_collection_ends (collection_id, business_id, kind, note, user_id) "
        "VALUES (%s, %s, %s, %s, %s)",
        (collection_id, caller.business_id, body.kind, body.note, caller.user_id),
    )
    if body.kind == "declined":
        return
    if found["method"] == "cheque" and found["cheque_date"] > today():  # The bank does not take it yet.
        cheques.add(caller, cheques.NewCheque(
            id=collection_id, party_id=found["party_id"], number=found["reference"][:30] or "-", day=found["cheque_date"],
            amount=found["amount"], note=f"Collected by {found['salesperson']}"[:300]))
        return
    cheque = f", cheque {found['reference']}" if found["method"] == "cheque" else ""
    note = f"Collected by {found['salesperson']}{cheque}"[:300]
    now = datetime.now(UTC)
    add_entry(caller, found["party_id"], -found["amount"], "payment", id=collection_id, note=note, at=now)
    record(
        caller, one_store(caller), "bank" if cheque else found["method"], found["amount"],
        "customer_payment", note=note, party_entry_id=collection_id, at=now,
    )
