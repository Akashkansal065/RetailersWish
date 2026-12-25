"""A page where customers see the goods and send an order. Nobody signs in there, so it
shows only what a price tag shows, and nothing is billed until the shop takes the order."""

import json
from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from psycopg import Connection
from pydantic import BaseModel, Field, StringConstraints

from app import pay
from app.core import Caller, between, lock, needs
from app.db import transaction
from app.fields import Note, Qty, ShopCode, rupees
from app.push import tell
from app.stock import KIT_PARTS
from app.taxes import round_off, times

router = APIRouter()

See = Annotated[Caller, needs("billing.online.view")]
Edit = Annotated[Caller, needs("billing.online.edit")]
# Enough for a busy shop, and a limit on how much a prankster can send.
PER_SHOP, PER_PHONE = 100, 5  # in an hour
# Medicines that need a prescription are never sold here.
SOLD = "i.schedule = '' AND i.active AND i.price > 0 AND (i.online OR b.online = 'all')"


def enter_shop(db: Connection, code: str) -> UUID:
    """Limit this transaction to the shop, as a sign-in would."""
    found = db.execute("SELECT find_online_shop(%s) AS id", (code.lower(),)).fetchone()["id"]
    if not found:
        raise HTTPException(404, "This shop has no online page")
    db.execute("SELECT set_config('app.business_id', %s, true)", (str(found),))
    return found


@router.get("/api/shop/{code}")
def shop_page(code: ShopCode, request: Request):
    with transaction(request.app.state.pool) as db:
        enter_shop(db, code)
        shop = db.execute("SELECT id, name, phone, online_note AS note, online_pay AS pay FROM businesses").fetchone()
        shop["pay"] = bool(shop["pay"] and pay.keys(db, shop.pop("id")))
        shop["items"] = db.execute(
            "SELECT i.id, i.name, i.unit, i.price, i.mrp, i.category, i.brand, i.style, i.size, i.colour, "
            "  CASE WHEN k.enough IS NOT NULL THEN k.enough ELSE i.is_service OR coalesce(m.qty, 0) > 0 END AS available, extract(epoch FROM f.changed_at)::bigint AS photo "
            "FROM items i CROSS JOIN businesses b LEFT JOIN item_photos f ON f.item_id = i.id LEFT JOIN (SELECT item_id, sum(qty) AS qty "
            f"  FROM stock_totals GROUP BY item_id) m ON m.item_id = i.id "
            # A kit is there when all its parts are.
            f"LEFT JOIN (SELECT p.kit, bool_and(coalesce((SELECT sum(t.qty) FROM stock_totals t WHERE t.item_id = p.item_id), 0) >= p.qty) "
            f"  AS enough FROM ({KIT_PARTS}) p GROUP BY p.kit) k ON k.kit = i.id WHERE {SOLD} "
            "ORDER BY i.category = '', i.category, i.name"
        ).fetchall()
    return shop


class OnlineLine(BaseModel):
    item_id: UUID
    qty: Annotated[Qty, Field(le=1_000_000)]


class OnlineOrder(BaseModel):
    id: UUID
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
    phone: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9+ -]{10,20}$")]
    address: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""
    note: Note = ""
    lines: Annotated[list[OnlineLine], Field(min_length=1, max_length=100)]


@router.post("/api/shop/{code}/orders", status_code=201)
def send_order(code: ShopCode, body: OnlineOrder, request: Request):
    with transaction(request.app.state.pool) as db:
        business = enter_shop(db, code)
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"{business}:online",))
        done = db.execute("SELECT total FROM online_orders WHERE id = %s", (body.id,)).fetchone()
        if done:
            return done
        digits = "".join(filter(str.isdigit, body.phone))[-10:]
        sent = db.execute(
            "SELECT count(*) AS shop, count(*) FILTER (WHERE "
            "  right(regexp_replace(phone, '\\D', '', 'g'), 10) = %s) AS phone "
            "FROM online_orders WHERE at > now() - interval '1 hour'", (digits,),
        ).fetchone()
        if sent["shop"] >= PER_SHOP or sent["phone"] >= PER_PHONE:
            raise HTTPException(429, "Too many orders just now. Please call the shop.")
        items = {row["id"]: row for row in db.execute(
            f"SELECT i.id, i.name, i.unit, i.price FROM items i CROSS JOIN businesses b "
            f"WHERE {SOLD} AND i.id = ANY(%s)", ([line.item_id for line in body.lines],),
        )}
        if len(items) != len(body.lines):
            raise HTTPException(422, "Something in your basket is no longer sold. Reload the page.")
        # The price is the shop's, never what the visitor's page says.
        lines = [
            {"item_id": str(line.item_id), "name": item["name"], "unit": item["unit"], "qty": line.qty,
             "price": item["price"]}
            for line in body.lines for item in [items[line.item_id]]
        ]
        net = sum(times(line["price"], line["qty"]) for line in lines)
        total = net + round_off(net)
        db.execute(
            "INSERT INTO online_orders (id, business_id, name, phone, address, note, lines, total) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            (body.id, business, body.name, body.phone, body.address, body.note, json.dumps(lines), total),
        )
        tell(db, business, None, "order", "New online order", f"{len(lines)} {'item' if len(lines) == 1 else 'items'} for {rupees(total)}", "online-orders")
    return {"total": total}


# ---- The customer follows an order. Its long random ID is the key, and only the customer has it. ----

STATE = (
    "coalesce((SELECT s.state FROM online_steps s WHERE s.order_id = o.id ORDER BY s.seq DESC LIMIT 1), "
    "  (SELECT e.kind FROM online_order_ends e WHERE e.order_id = o.id), 'new')"
)


@router.get("/api/shop/{code}/orders/{order_id}")
def follow(code: ShopCode, order_id: UUID, request: Request):
    with transaction(request.app.state.pool) as db:
        business = enter_shop(db, code)
        order = db.execute(
            f"SELECT o.lines, o.total, o.at, {STATE} AS state FROM online_orders o "
            "WHERE o.id = %s AND o.at > now() - interval '90 days'", (order_id,)).fetchone()
        if not order:
            raise HTTPException(404, "There is no such order")
        shop = db.execute("SELECT name, phone, online_pay FROM businesses").fetchone()
        held = pay.keys(db, business)
        asked = db.execute(
            "SELECT * FROM payment_requests WHERE order_id = %s ORDER BY at DESC FOR UPDATE", (order_id,)).fetchall()
        paid = any(pay.came(db, held, one) for one in asked)
    return {**order, "shop": shop["name"], "phone": shop["phone"], "paid": paid,
            "can_pay": bool(held and shop["online_pay"] and not paid and order["total"] >= 100
                            and order["state"] not in ("declined", "delivered"))}


@router.post("/api/shop/{code}/orders/{order_id}/pay")
def pay_order(code: ShopCode, order_id: UUID, request: Request):
    with transaction(request.app.state.pool) as db:
        business = enter_shop(db, code)
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"{business}:{order_id}",))
        order = db.execute(
            f"SELECT o.total, {STATE} AS state FROM online_orders o WHERE o.id = %s AND o.at > now() - interval '90 days'",
            (order_id,)).fetchone()
        shop = db.execute("SELECT name, online_pay FROM businesses").fetchone()
        held = pay.keys(db, business)
        if not order or not held or not shop["online_pay"] or order["state"] in ("declined", "delivered"):
            raise HTTPException(409, "This order cannot be paid here. Please call the shop.")
        old = db.execute("SELECT * FROM payment_requests WHERE order_id = %s", (order_id,)).fetchone()
        if old:  # One order has one link, so nobody pays twice.
            if pay.came(db, held, old):
                raise HTTPException(409, "This order is paid already")
            return {"link": old["link"]}
        back = f"{pay.home(request)}/#/order/{code}/{order_id}"
        return {"link": pay.ask_for(db, business, held, "online", order["total"], f"Order at {shop['name']}", back, order_id)}


class OrderStep(BaseModel):
    state: Literal["packed", "on_the_way", "delivered"]


@router.post("/api/online-orders/{order_id}/steps", status_code=204)
def step(order_id: UUID, body: OrderStep, caller: Edit):
    if not caller.db.execute(
        "SELECT 1 FROM online_order_ends WHERE order_id = %s AND kind = 'taken'", (order_id,)
    ).fetchone():
        raise HTTPException(409, "Take the order first")
    caller.db.execute(
        "INSERT INTO online_steps (business_id, order_id, state, user_id) VALUES (%s, %s, %s, %s)",
        (caller.business_id, order_id, body.state, caller.user_id))


@router.get("/api/online-orders")
def online_orders(start: date, end: date, caller: See):
    """Orders that nobody has answered, and those of this period."""
    return caller.db.execute(
        "SELECT o.id, o.name, o.phone, o.address, o.note, o.lines, o.total, o.at, o.party_id, o.party_ref, "
        f"      {STATE} AS state, u.name AS by, "
        "       EXISTS (SELECT FROM payment_requests q WHERE q.order_id = o.id AND q.paid_at IS NOT NULL) AS paid "
        "FROM online_orders o LEFT JOIN online_order_ends e ON e.order_id = o.id "
        "LEFT JOIN users u ON u.id = e.user_id "
        "WHERE e.order_id IS NULL OR (o.at >= %s AND o.at < %s) "
        "ORDER BY e.order_id IS NULL DESC, o.at DESC LIMIT 1000", between(start, end),
    ).fetchall()


class End(BaseModel):
    kind: Literal["taken", "declined"]


@router.post("/api/online-orders/{order_id}/end", status_code=204)
def end_order(order_id: UUID, body: End, caller: Edit):
    unanswered(caller, order_id)
    answer(caller, order_id, body.kind)


def unanswered(caller: Caller, order_id: UUID) -> dict:
    lock(caller, order_id)
    order = caller.db.execute("SELECT * FROM online_orders WHERE id = %s", (order_id,)).fetchone()
    if not order:
        raise HTTPException(404, "Not found")
    if caller.db.execute("SELECT 1 FROM online_order_ends WHERE order_id = %s", (order_id,)).fetchone():
        raise HTTPException(409, "Someone already answered this order")
    return order


def answer(caller: Caller, order_id: UUID, kind: str) -> None:
    caller.db.execute(
        "INSERT INTO online_order_ends (order_id, business_id, kind, user_id) VALUES (%s, %s, %s, %s)",
        (order_id, caller.business_id, kind, caller.user_id),
    )
