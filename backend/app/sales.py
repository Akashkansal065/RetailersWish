"""Bills made at the counters, and customer returns.

A bill is finished and printed on the counter's device, sometimes without
internet, and arrives here later. So the server never changes a bill. It refuses
one only when the sums or the number are wrong, and otherwise saves it and flags
anything the owner should look at.
"""

import re
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, HTTPException
from pydantic import AwareDatetime, BaseModel, Field, ValidationError

from app import approvals, documents, medical, recipes, serials
from app.core import (
    IST,
    Caller,
    between,
    every_store,
    financial_year,
    fingerprint,
    held_by,
    lock,
    needs,
    one_store,
    today,
)
from app.db import limit_to_store
from app.deliveries import Delivery, add_delivery
from app.documents import Line
from app.dues import COUNTS_AS_OVERDUE, LIMIT
from app.fields import MAX_AMOUNT, Free, Gstin, Name, Note, Paise, Qty, StateCode
from app.items import list_items
from app.loyalty import Points, enter, points_part, points_problem, settle_points, take_back_points
from app.members import join, leave
from app.money import Payment, record
from app.notes import approve_refund, give_back, late_flags
from app.offers import for_counter, free_for, offers_problem, price_for
from app.parties import add_entry
from app.price_lists import price_lists
from app.registrations import of_store
from app.serials import Serials
from app.stock import AVERAGE, HELD, batches_in_stock
from app.taxes import inside, round_off, rupees, times
from app.vouchers import Credit, problem_with, spend

router = APIRouter()

Counter = Annotated[Caller, needs("billing.counter.edit")]
SeeBills = Annotated[Caller, needs("billing.counter.edit", "billing.bills.view")]


# ---- Setting up a counter ----


class NewCounter(BaseModel):
    name: Name
    device_id: UUID


@router.post("/api/counters")
def take_counter(body: NewCounter, caller: Counter):
    """Give this device its own bill number series for a counter."""
    lock(caller, "counters")
    store = one_store(caller)
    row = caller.db.execute(
        "SELECT code, store_id FROM counters WHERE device_id = %s AND name = %s AND store_id = %s",
        (body.device_id, body.name, store),
    ).fetchone()
    if not row:
        with every_store(caller):  # The number series is shared by all stores.
            count = caller.db.execute("SELECT count(*) AS n FROM counters").fetchone()["n"]
        if count >= 999:
            raise HTTPException(409, "This shop has used all 999 bill number series")
        row = caller.db.execute(
            "INSERT INTO counters (business_id, store_id, code, name, device_id, user_id) "
            "VALUES (%s, %s, %s, %s, %s, %s) RETURNING code, store_id",
            (caller.business_id, store, f"S{count + 1}", body.name, body.device_id,
             caller.user_id),
        ).fetchone()
    return row


@router.get("/api/counter-data")
def counter_data(caller: Counter, code: str):
    """Everything a counter keeps so that it can bill without internet."""
    with every_store(caller):
        counter = caller.db.execute(
            "SELECT c.store_id, s.name FROM counters c JOIN stores s ON s.id = c.store_id "
            "WHERE c.code = %s", (code,),
        ).fetchone()
    if not counter:
        raise HTTPException(404, "This counter is not set up")
    if caller.home and caller.home != counter["store_id"]:
        raise HTTPException(403, f"This counter belongs to {counter['name']}, not to your store")
    # A counter always shows its own store, whichever one the other screens show.
    caller.store = counter["store_id"]
    limit_to_store(caller.db, caller.store)
    year = financial_year(datetime.now(UTC))
    last = caller.db.execute(
        "SELECT max(number) AS number FROM documents WHERE kind = 'sale' AND number LIKE %s",
        (f"{code}/{year}/%",),
    ).fetchone()["number"]
    return {
        "business": caller.db.execute(
            "SELECT code, name, gst_scheme, gstin, state_code, phone, bill_footer, stock_check, cleaned_at, "
            "  coalesce((SELECT r.discount_limit FROM users u JOIN roles r ON r.id = u.role_id WHERE u.id = %s), discount_limit) AS discount_limit, "
            "       (privacy_name || privacy_phone || privacy_email) <> '' AS privacy, "
            "       point_spend, point_value, upi_id, medical, distributor, rx_ask, scale_prefix, scale_holds, "
            "  EXISTS (SELECT FROM shop_keys k WHERE k.name = 'razorpay.key_secret') AS pays "
            "FROM businesses", (caller.user_id,)
        ).fetchone() | of_store(caller, caller.store),
        "store": caller.db.execute(
            "SELECT id, name, address, drug_licence, pharmacist, fssai FROM stores WHERE id = %s", (caller.store,)
        ).fetchone(),
        "items": list_items(caller, active_only=True),
        "customers": caller.db.execute(
            "SELECT p.id, p.name, p.phone, p.gstin, p.wholesale, p.address, p.drug_licence, "
            f"      p.credit_days, p.price_list_id, p.level_id, p.member_until, {COUNTS_AS_OVERDUE} AS overdue, "
            f"      ({LIMIT} - coalesce(e.balance, 0))::bigint AS credit_left, "
            "       coalesce(q.points, 0)::bigint AS points "
            "FROM parties p "
            "LEFT JOIN (SELECT party_id, sum(amount) AS balance FROM party_entries "
            "           GROUP BY party_id) e ON e.party_id = p.id "
            "LEFT JOIN (SELECT party_id, sum(points) AS points FROM point_entries "
            "           GROUP BY party_id) q ON q.party_id = p.id "
            "WHERE p.kind = 'customer' AND p.active ORDER BY p.name"
        ).fetchall(),
        "offers": for_counter(caller),
        "levels": caller.db.execute("SELECT id, name, points_percent FROM member_levels ORDER BY name").fetchall(),
        "price_lists": price_lists(caller, active_only=True),
        "doctors": medical.doctors(caller),
        "salespeople": caller.db.execute(
            "SELECT id, name FROM salespeople WHERE active ORDER BY name"
        ).fetchall(),
        "batches": batches_in_stock(caller),
        "serials": serials.for_counter(caller),
        "last_seq": {"year": year, "seq": int(last.rsplit("/", 1)[1]) if last else 0},
    }


@router.get("/api/customers/{party_id}/last-bills")
def last_bills(party_id: UUID, caller: Counter):
    """What a customer bought lately, in any store, to sell the same again at the same price."""
    with every_store(caller):
        return caller.db.execute(
            "SELECT d.id, d.number, d.at, d.total, (SELECT jsonb_agg(jsonb_build_object('item_id', l.item_id, 'name', l.name, "
            "    'unit', l.unit, 'qty', l.qty, 'price', l.price, 'total', l.total) ORDER BY l.line) FROM document_lines l "
            "  WHERE l.document_id = d.id) AS lines "
            "FROM documents d WHERE d.party_id = %s AND d.kind = 'sale' ORDER BY d.at DESC LIMIT 10", (party_id,)).fetchall()


# ---- Receiving bills ----


class BillLine(BaseModel):
    item_id: UUID
    name: Name
    hsn: Annotated[str, Field(max_length=8)]
    unit: Annotated[str, Field(max_length=10)]
    gst_bp: Annotated[int, Field(ge=0, le=10000)]
    qty: Qty
    free: Free = 0
    price: Paise
    discount: Annotated[int, Field(ge=0, le=MAX_AMOUNT)]
    batch_id: UUID | None = None  # The one that expires first, unless the cashier chose.
    serials: Serials = []


class OfferUsed(BaseModel):
    id: UUID
    amount: Annotated[int, Field(gt=0, le=MAX_AMOUNT)]


class Bill(BaseModel):
    id: UUID
    counter: Annotated[str, Field(max_length=4)]
    seq: Annotated[int, Field(gt=0, le=999_999)]
    number: str
    at: AwareDatetime
    user_id: UUID
    party_id: UUID | None = None
    party_name: Annotated[str, Field(max_length=120)] = ""
    party_gstin: Gstin | None = None
    place: StateCode = ""
    interstate: bool = False
    gst_scheme: Literal["regular", "composition", "unregistered"]
    lines: Annotated[list[BillLine], Field(min_length=1, max_length=500)]
    round_off: Annotated[int, Field(ge=-100, le=100)]
    total: Annotated[int, Field(ge=0, le=MAX_AMOUNT)]
    party_ref: Annotated[str, Field(max_length=60)] = ""  # the customer's own order number
    payments: Annotated[list[Payment], Field(max_length=6)]
    credits: Annotated[list[Credit], Field(max_length=10)] = []  # paid with vouchers
    points: Points | None = None  # paid with loyalty points
    # How much of the discounts came from offers. The rest was typed by the cashier.
    offers: Annotated[list[OfferUsed], Field(max_length=100)] = []
    coupon: Annotated[str, Field(max_length=20)] = ""  # the code of an offer
    order_id: UUID | None = None  # the customer order or quotation that this bill is for
    advance: Annotated[int, Field(ge=0, le=MAX_AMOUNT)] = 0  # part of what is unpaid here
    from_id: UUID | None = None  # the repair or the online order whose agreed prices these are
    salesperson_id: UUID | None = None
    delivery: Delivery | None = None
    rx: medical.Prescription | None = None
    note: Note = ""
    approval_id: UUID | None = None  # what someone agreed to before the bill was made

    @property
    def paid(self) -> int:
        points = self.points.amount if self.points else 0
        return sum(one.amount for one in [*self.payments, *self.credits]) + points


class Refused(Exception):
    pass


def tax_lines(bill: Bill, items: dict[UUID, dict]) -> list[Line]:
    lines = []
    for number, line in enumerate(bill.lines, start=1):
        gross = times(line.price, line.qty)
        if line.discount > gross:
            raise Refused(f"the discount on {line.name} is more than its price")
        if line.item_id not in items:
            raise Refused(f"{line.name} is not in this shop's item list")
        if bill.gst_scheme != "regular" and line.gst_bp:
            raise Refused("this shop's GST scheme does not allow charging tax on a bill")
        lines.append(Line(
            number, line.item_id, line.name, line.hsn, line.unit, line.gst_bp, line.qty,
            line.price, line.discount, inside(gross - line.discount, line.gst_bp, bill.interstate),
            items[line.item_id]["cost"], line.batch_id, free=line.free,
            schedule=items[line.item_id]["schedule"],
        ))
    return lines


def check_sums(bill: Bill, lines: list[Line]) -> None:
    year = financial_year(bill.at)
    if bill.number != f"{bill.counter}/{year}/{bill.seq:06d}":
        raise Refused("the bill number does not match its counter, year and sequence")
    net = sum(line.tax.total for line in lines)
    if bill.round_off not in (0, round_off(net)) or bill.total != net + bill.round_off:
        raise Refused("the total does not match the lines")
    if len({credit.code for credit in bill.credits}) < len(bill.credits):
        raise Refused("the same store credit is used twice")
    if len({offer.id for offer in bill.offers}) < len(bill.offers):
        raise Refused("the same offer is listed twice")
    if sum(offer.amount for offer in bill.offers) > sum(line.discount for line in bill.lines):
        raise Refused("the offers are more than the discount")
    if bill.paid > bill.total:
        raise Refused("the payments are more than the total")
    if bill.advance > bill.total - bill.paid:
        raise Refused("the advance is more than what is left to pay")


def below_cost(line: Line) -> bool:
    """A paisa per unit is only the rounding of the average cost."""
    return line.cost is not None and (
        line.tax.taxable < times(max(line.cost - 1, 0), line.qty + line.free)
    )


DISCOUNT, FREE = "Discount above the limit", "More free goods than the scheme gives"
CREDIT, OLD_DUES = "Above the customer's credit limit", "The customer had overdue bills"


class Goods(BaseModel):
    """The part of a bill that a manager can agree to before it is made."""

    lines: Annotated[list[BillLine], Field(min_length=1, max_length=500)]
    offers: Annotated[list[OfferUsed], Field(max_length=100)] = []
    party_id: UUID | None = None
    advance: Annotated[int, Field(ge=0, le=MAX_AMOUNT)] = 0


def typed_discount(goods: Goods | Bill) -> int:
    """What the cashier took off, without the shop's own offers."""
    return sum(line.discount for line in goods.lines) - sum(offer.amount for offer in goods.offers)


def may_give(goods: Goods | Bill, items: dict[UUID, dict], usual: int) -> int:
    """The discount within the limit, in hundredths of a paisa. An item can have its own limit."""
    return sum(times(line.price, line.qty) * (usual if (own := items[line.item_id]["discount_limit"]) is None else own)
               for line in goods.lines)


def exceptions(goods: Goods | Bill, unpaid: int, items: dict[UUID, dict], customer: dict | None,
               discount_limit: int, allowed: frozenset[str]) -> list[str]:
    """What a cashier may only do when someone agrees."""
    found = []
    if "billing.discounts.edit" not in allowed:
        if typed_discount(goods) * 100 > may_give(goods, items, discount_limit):
            found.append(DISCOUNT)
        if any(line.free > free_for(items[line.item_id], line.qty) for line in goods.lines):
            found.append(FREE)
    if customer and unpaid > 0 and "customers.limits.edit" not in allowed:
        if customer["credit_limit"] is not None and customer["balance"] + unpaid > customer["credit_limit"]:
            found.append(CREDIT)
        if unpaid > goods.advance and customer["overdue"] > 0:
            found.append(OLD_DUES)
    return found


def bill_mark(goods: Goods | Bill) -> bytes:
    """The goods, their prices and the customer. How the money is paid may still change."""
    return approvals.mark("bill", goods.party_id, [
        [[str(line.item_id), line.qty, line.free, line.price, line.discount] for line in goods.lines],
        sorted([str(offer.id), offer.amount] for offer in goods.offers), goods.advance,
    ])


class BillPlan(Goods):
    unpaid: Annotated[int, Field(ge=0, le=MAX_AMOUNT)]


@approvals.guarded("bill", "billing.counter.edit")
def plan_bill(body: BillPlan, caller: Caller) -> None:
    """Not a route: a bill is made on the counter's device, so only its plan comes here first."""
    items = {
        row["id"]: row for row in caller.db.execute(
            "SELECT id, scheme_buy, scheme_free, discount_limit FROM items WHERE id = ANY(%s)", ([line.item_id for line in body.lines],))
    }
    if any(line.item_id not in items for line in body.lines):
        raise HTTPException(404, "No such item")
    customer = find_customer(caller, body.party_id) if body.party_id else None
    limit = caller.db.execute(
        "SELECT coalesce(r.discount_limit, b.discount_limit) AS n FROM users u JOIN roles r ON r.id = u.role_id "
        "CROSS JOIN businesses b WHERE u.id = %s", (caller.user_id,)).fetchone()["n"]
    found = exceptions(body, body.unpaid, items, customer, limit, caller.permissions)
    if not found:
        return
    gross = sum(times(line.price, line.qty) for line in body.lines)
    typed, off = typed_discount(body), sum(line.discount for line in body.lines)
    parts = [f"Bill of {rupees(gross - off)}" + (f" for {customer['name']}" if customer else "")]
    if DISCOUNT in found:
        parts.append(f"discount {rupees(typed)} ({typed * 100 / gross:.3g}%, the limit is {may_give(body, items, limit) / gross:.3g}%)")
    if FREE in found:
        extra = [line for line in body.lines if line.free > free_for(items[line.item_id], line.qty)]
        parts.append("free goods: " + ", ".join(f"{line.free / 1000:g} {line.name}" for line in extra[:5])
                     + (f" and {len(extra) - 5} more" if len(extra) > 5 else ""))
    if CREDIT in found:
        parts.append(f"{rupees(body.unpaid)} on credit, owes {rupees(customer['balance'])} already, "
                     f"the limit is {rupees(customer['credit_limit'])}")
    if OLD_DUES in found:
        parts.append(f"{rupees(customer['overdue'])} is overdue"
                     + ("" if CREDIT in found else f", and {rupees(body.unpaid)} more goes on credit"))
    raise approvals.Needed("bill", None, "; ".join(parts), bill_mark(body), body.unpaid, one_store(caller), found, body.party_id)


def find_customer(caller: Caller, party_id: UUID) -> dict | None:
    return caller.db.execute(
        "SELECT p.name, p.wholesale, p.level_id, p.member_until, p.credit_days, p.price_list_id, p.drug_licence, "
        f"  {LIMIT} AS credit_limit, {COUNTS_AS_OVERDUE} AS overdue, coalesce((SELECT sum(amount) FROM party_entries e "
        "  WHERE e.party_id = p.id), 0)::bigint AS balance "
        "FROM parties p WHERE p.id = %s AND p.kind = 'customer'", (party_id,)
    ).fetchone()


def things_to_check(
    caller: Caller, bill: Bill, lines: list[Line], items: dict[UUID, dict], customer: dict | None
) -> list[str]:
    """Reasons for the owner to look at a bill. None of them stops it."""
    flags = []
    role = caller.db.execute(
        "SELECT r.is_owner, r.permissions, r.discount_limit FROM users u JOIN roles r ON r.id = u.role_id "
        "WHERE u.id = %s", (bill.user_id,),
    ).fetchone()
    allowed = held_by(role)
    agreed = {
        (row["item_id"], row["price"]) for row in caller.db.execute(
            "SELECT l.item_id, l.price FROM sale_order_lines l JOIN sale_orders o ON o.id = l.order_id WHERE o.id = %(order)s "
            # A quotation holds only until its last day, unless somebody who may decide lets it.
            "  AND (o.kind = 'order' OR o.due IS NULL OR o.due >= %(day)s OR %(may)s) UNION ALL "
            "SELECT (x ->> 'item_id')::uuid, (x ->> 'price')::bigint FROM ("
            "  SELECT lines FROM work_orders WHERE id = %(from)s UNION ALL SELECT lines FROM online_orders WHERE id = %(from)s"
            "  UNION ALL SELECT jsonb_build_array(jsonb_build_object('item_id', item_id, 'price', price)) FROM contracts WHERE id = %(from)s"
            ") o CROSS JOIN LATERAL jsonb_array_elements(o.lines) x", {
                "order": bill.order_id, "from": bill.from_id, "day": bill.at.astimezone(IST).date(), "may": "billing.discounts.edit" in allowed}
        )
    }
    batches = {
        row["id"]: row["price"] for row in caller.db.execute(
            "SELECT id, price FROM batches WHERE price IS NOT NULL AND id = ANY(%s)",
            ([line.batch_id for line in bill.lines if line.batch_id],),
        )
    }
    price_list = None
    if customer and customer["price_list_id"]:
        price_list = next(
            (one for one in price_lists(caller, True) if one["id"] == customer["price_list_id"]), None
        )
    rows = []
    for line in bill.lines:
        item = items[line.item_id]
        usual = batches.get(line.batch_id, item["price"])
        expected, cheap = price_for(
            item, line.qty, usual, bool(customer and customer["wholesale"]), price_list
        )
        rows.append({
            "item": item, "qty": line.qty, "price": line.price, "wholesale": cheap,
            "expected": expected,
        })
    if any(
        row["price"] != row["expected"] and (row["item"]["id"], row["price"]) not in agreed and not row["item"]["ask_price"]
        for row in rows
    ):
        flags.append("Price differs from the item list")
    if any(row["item"]["ask_price"] and row["item"]["mrp"] is not None and row["price"] > row["item"]["mrp"] for row in rows):
        flags.append("Sold above the MRP")
    business = caller.db.execute(
        "SELECT b.gst_scheme, t.state_code, b.discount_limit, b.locked_until FROM businesses b, store_tax t "
        "WHERE b.id = t.business_id AND t.id = (SELECT store_id FROM counters WHERE code = %s)", (bill.counter,)
    ).fetchone()
    if bill.gst_scheme != business["gst_scheme"] or (
        bill.gst_scheme == "regular"
        and any(line.gst_bp != items[line.item_id]["gst_bp"] for line in bill.lines)
    ):
        flags.append("GST rate or scheme differs from the current settings")
    if bill.interstate != bool(bill.place and bill.place != business["state_code"]):
        flags.append("Check whether IGST applies")
    limit = business["discount_limit"] if role["discount_limit"] is None else role["discount_limit"]
    unusual = exceptions(bill, bill.total - bill.paid, items, customer, limit, allowed)
    flags += unusual
    if unusual:
        agreed_to = approvals.covered(
            caller, bill.approval_id, bill.user_id, bill.at, bill_mark(bill), bill.total - bill.paid)
        flags = [flag for flag in flags if flag not in agreed_to]
    if bill.party_id and bill.party_ref and caller.db.execute(
        "SELECT 1 FROM documents WHERE party_id = %s AND kind = 'sale' AND lower(party_ref) = lower(%s)",
        (bill.party_id, bill.party_ref)).fetchone():
        flags.append("The customer's order number is on an earlier bill")
    claimed = {offer.id: offer.amount for offer in bill.offers}
    if any(below_cost(line) for line in lines):
        flags.append(documents.BELOW_COST)
    flags += medical.problems(caller, bill, items, customer)
    flags.append(offers_problem(caller, claimed, rows, bill.at, customer, bill.coupon))
    flags.append(points_problem(caller, bill))
    flags.append(held_problem(caller, bill, lines))
    # The goods are already sold, so the bill is kept. The return for that month may need a change.
    if business["locked_until"] and bill.at.astimezone(IST).date() <= business["locked_until"]:
        flags.append("Dated in a locked month")
    now = datetime.now(UTC)
    if bill.at > now + timedelta(minutes=10):
        flags.append("The counter's clock was ahead")
    elif bill.at < now - timedelta(days=7):
        flags.append("Sent more than 7 days late")
    return [flag for flag in flags if flag]


def held_problem(caller: Caller, bill: Bill, lines: list[Line]) -> str:
    """Goods that were kept for another customer's order."""
    store = caller.db.execute("SELECT store_id FROM counters WHERE code = %s", (bill.counter,)).fetchone()["store_id"]
    taken: dict[UUID, int] = {}
    parts = recipes.parts_sold(caller, lines, None)
    for line in lines:
        for item_id, qty in parts.get(line.line, [(line.item_id, line.qty + line.free)]):
            taken[item_id] = taken.get(item_id, 0) + qty
    short = [row["name"] for row in caller.db.execute(
        f"SELECT i.id, i.name, h.qty AS held, coalesce((SELECT sum(t.qty) FROM stock_totals t WHERE t.item_id = i.id "
        f"  AND t.store_id = %(store)s), 0)::bigint AS stock FROM (SELECT item_id, sum(qty) AS qty FROM ({HELD}) x "
        "  WHERE store_id = %(store)s AND order_id IS DISTINCT FROM %(order)s AND item_id = ANY(%(items)s) GROUP BY item_id) h "
        "JOIN items i ON i.id = h.item_id WHERE h.qty > 0", {"store": store, "order": bill.order_id, "items": list(taken)},
    ).fetchall() if row["stock"] - taken[row["id"]] < row["held"]]
    if short:
        return "Sold goods that are held for an order"
    if caller.db.execute("SELECT stock_check AS n FROM businesses").fetchone()["n"] != "stop":
        return ""
    # Counters stop this by themselves, except without internet.
    gone = caller.db.execute(
        "SELECT i.id, coalesce((SELECT sum(t.qty) FROM stock_totals t WHERE t.item_id = i.id AND t.store_id = %s), 0)::bigint AS stock "
        "FROM items i WHERE NOT i.is_service AND i.id = ANY(%s)", (store, list(taken))).fetchall()
    return "Sold more than was in stock" if any(row["stock"] < taken[row["id"]] for row in gone) else ""


def due_day(bill: Bill, customer: dict | None) -> date | None:
    """When the unpaid part is due. Later changes of the terms do not move it."""
    if not customer or customer["credit_days"] is None or bill.paid + bill.advance >= bill.total:
        return None
    return bill.at.astimezone(IST).date() + timedelta(days=customer["credit_days"])


def save_bill(caller: Caller, bill: Bill) -> str:
    request_hash = fingerprint(bill)
    if documents.saved_before(caller, bill.id, request_hash):
        return "already_saved"
    cleaned = caller.db.execute("SELECT cleaned_at FROM businesses").fetchone()["cleaned_at"]
    if cleaned and bill.at < cleaned:
        raise Refused("it is from before the shop started clean, when it was practising")
    # Bills that a counter made without internet, before the end, are still welcome.
    if caller.closed_from and bill.at >= caller.closed_from:
        raise Refused("the subscription has ended. Renew it, then press “Try again”")
    counter = caller.db.execute(
        "SELECT store_id FROM counters WHERE code = %s", (bill.counter,)
    ).fetchone()
    if not counter:
        raise Refused("this counter is not set up")
    if not caller.db.execute("SELECT 1 FROM users WHERE id = %s", (bill.user_id,)).fetchone():
        raise Refused("the cashier is not on this shop's staff")
    items = {
        row["id"]: row for row in caller.db.execute(
            f"SELECT i.id, i.price, i.gst_bp, {AVERAGE} AS cost, i.category, i.brand, "
            "       i.wholesale_price, i.wholesale_qty, i.schedule, i.scheme_buy, i.scheme_free, i.ask_price, i.mrp, i.discount_limit "
            "FROM items i WHERE i.id = ANY(%s)",
            ([line.item_id for line in bill.lines],),
        )
    }
    for item_id, cost in recipes.kit_costs(caller, list(items)).items():
        items[item_id]["cost"] = cost
    known = {
        (row["id"], row["item_id"]) for row in caller.db.execute(
            "SELECT id, item_id FROM batches WHERE id = ANY(%s)",
            ([line.batch_id for line in bill.lines if line.batch_id],),
        )
    }
    if any(line.batch_id and (line.batch_id, line.item_id) not in known for line in bill.lines):
        raise Refused("a batch on the bill does not belong to its item")
    lines = tax_lines(bill, items)
    check_sums(bill, lines)
    paid = bill.paid
    customer = None
    if bill.party_id:
        customer = find_customer(caller, bill.party_id)
        if not customer:
            raise Refused("the customer is not in this shop's list")
    elif paid < bill.total:
        raise Refused("a bill that is not fully paid needs a customer")
    elif bill.points:
        raise Refused("points need a customer")
    if bill.offers and caller.db.execute(
        "SELECT count(*) AS n FROM offers WHERE id = ANY(%s)", ([one.id for one in bill.offers],)
    ).fetchone()["n"] < len(bill.offers):
        raise Refused("an offer on the bill is not in this shop's list")
    if bill.order_id and not caller.db.execute(
        "SELECT 1 FROM sale_orders WHERE id = %s", (bill.order_id,)
    ).fetchone():
        raise Refused("the customer's order is not in this shop's list")
    seller = bill.salesperson_id and caller.db.execute(
        "SELECT commission_bp FROM salespeople WHERE id = %s", (bill.salesperson_id,)).fetchone()
    if bill.salesperson_id and not seller:
        raise Refused("the salesperson is not in this shop's list")

    problems = [problem_with(caller, credit, bill.at) for credit in bill.credits]
    documents.save(caller, {
        "id": bill.id, "store_id": counter["store_id"], "kind": "sale", "number": bill.number,
        "at": bill.at, "user_id": bill.user_id, "party_id": bill.party_id,
        "party_name": bill.party_name, "party_gstin": bill.party_gstin, "place": bill.place,
        "gst_scheme": bill.gst_scheme, "round_off": bill.round_off, "note": bill.note,
        "sale_order_id": bill.order_id, "advance": bill.advance,
        "salesperson_id": bill.salesperson_id, "commission_bp": seller["commission_bp"] if seller else None,
        "party_ref": bill.party_ref.strip(),
        "due": due_day(bill, customer),
        "flags": [*things_to_check(caller, bill, lines, items, customer), *filter(None, problems),
                  *serials.problems(caller, bill)],
        "request_hash": request_hash,
    }, lines)
    for payment in bill.payments:
        record(
            caller, counter["store_id"], payment.method, payment.amount, "sale",
            document_id=bill.id, at=bill.at, user_id=bill.user_id,
        )
    for credit in bill.credits:
        spend(caller, credit, bill)
    for offer in bill.offers:
        caller.db.execute(
            "INSERT INTO document_offers VALUES (%s, %s, %s, %s)",
            (caller.business_id, bill.id, offer.id, offer.amount),
        )
    settle_points(caller, bill)
    join(caller, bill.party_id, bill.lines, bill.at)
    serials.sell(caller, bill)
    if bill.rx:
        medical.save(caller, bill.id, bill.rx)
    if bill.delivery:
        add_delivery(caller, bill.id, bill.delivery)
    if paid < bill.total:
        add_entry(
            caller, bill.party_id, bill.total - paid, "document",
            document_id=bill.id, at=bill.at, user_id=bill.user_id,
        )
    return "saved"


@router.post("/api/bills")
def receive_bills(
    bills: Annotated[list[dict], Field(max_length=100)],
    caller: Annotated[Caller, needs("billing.counter.edit", after_end=True)],
):
    """Save bills from a counter. Each is judged alone, so one bad bill cannot hold up
    the rest, and sending a bill again changes nothing. Each goes to its counter's store,
    even if the person sending it works elsewhere by now."""
    # Many bills touch the same items in any order. Alone, they cannot block another request
    # that waits for them.
    lock(caller, "stock", shared=len(bills) < 2)
    with every_store(caller):
        return save_bills(caller, bills)


def save_bills(caller: Caller, bills: list[dict]) -> list[dict]:
    results = []
    for raw in bills:
        result = {"id": raw.get("id"), "status": "refused"}
        try:
            with caller.db.transaction():
                result["status"] = save_bill(caller, Bill.model_validate(raw))
        except ValidationError as error:
            first = error.errors()[0]
            result["reason"] = f"{'.'.join(map(str, first['loc']))}: {first['msg']}"
        except Refused as error:
            result["reason"] = str(error)
        except HTTPException as error:
            result["reason"] = error.detail
        except psycopg.errors.UniqueViolation:
            result["reason"] = "another bill already has this number"
        except (psycopg.errors.IntegrityError, psycopg.errors.DataError):
            result["reason"] = "the bill's details do not fit together"
        results.append(result)
    return results


# ---- Looking at bills ----


@router.get("/api/bills")
def bills(
    caller: SeeBills,
    start: date | None = None,
    end: date | None = None,
    search: str = "",
    to_check: bool = False,
):
    """Newest first, up to 300. Without "Everyone's bills", people see only their own."""
    period = between(start or today(), end or start or today())
    if search:
        period = (datetime(2000, 1, 1, tzinfo=UTC), datetime(2100, 1, 1, tzinfo=UTC))
    return caller.db.execute(
        "SELECT d.id, d.number, d.at, d.party_name, d.total, array_remove(d.flags, %(hidden)s) AS flags, "
        "       u.name AS made_by, s.name AS store, " + documents.TAKEN_OFF + " AS returned "
        "FROM documents d JOIN users u ON u.id = d.user_id JOIN stores s ON s.id = d.store_id "
        "WHERE d.kind = 'sale' AND d.at >= %(start)s AND d.at < %(end)s "
        "  AND (%(all)s OR d.user_id = %(me)s) AND (NOT %(check)s OR array_remove(d.flags, %(hidden)s) <> '{}') "
        "  AND (%(search)s = '' OR strpos(lower(d.number), lower(%(search)s)) > 0 "
        # Somebody who lost the bill knows their phone number, or has the thing itself.
        "       OR (length(%(search)s) >= 4 AND (EXISTS (SELECT FROM parties p WHERE p.id = d.party_id AND %(digits)s <> '' "
        "           AND strpos(regexp_replace(p.phone, '[^0-9]', '', 'g'), %(digits)s) > 0) "
        "         OR EXISTS (SELECT FROM serial_moves s WHERE s.document_id = d.id AND lower(s.number) = lower(%(search)s)) "
        "         OR EXISTS (SELECT FROM document_lines l WHERE l.document_id = d.id AND strpos(lower(l.name), lower(%(search)s)) > 0))) "
        "       OR strpos(lower(d.party_name), lower(%(search)s)) > 0) "
        "ORDER BY d.at DESC LIMIT 300",
        {
            "start": period[0], "end": period[1], "all": caller.can("billing.bills.view"),
            "me": caller.user_id, "check": to_check,
            "hidden": None if caller.can("items.cost.view") else documents.BELOW_COST, "search": search.strip(),
            "digits": re.sub(r"[^0-9]", "", search)[-10:] if len(re.sub(r"[^0-9]", "", search)) >= 6 else "",
        },
    ).fetchall()


@router.get("/api/bills/{bill_id}")
def bill(bill_id: UUID, caller: SeeBills):
    found = documents.load(caller, bill_id, "sale")
    if not (caller.can("billing.bills.view") or caller.can("billing.returns.edit")) and found["user_id"] != caller.user_id:
        raise HTTPException(404, "Not found")
    return found


# ---- Returns ----


class ReturnLine(BaseModel):
    line: int
    qty: Qty
    serials: Serials = []


class Return(BaseModel):
    id: UUID
    bill_id: UUID
    lines: Annotated[list[ReturnLine], Field(min_length=1, max_length=500)]
    refunds: Annotated[list[Payment], Field(max_length=6)] = []
    credit: Credit | None = None  # the part to give as store credit
    note: Note = ""


@router.get("/api/returns")
def returns(
    start: date, end: date, caller: Annotated[Caller, needs("billing.returns.view")]
):
    return caller.db.execute(
        "SELECT d.id, d.kind, d.number, d.at, d.party_name, d.total, d.note, d.flags, "
        "       o.number AS bill, "
        "       u.name AS made_by, s.name AS store "
        "FROM documents d JOIN documents o ON o.id = d.original_id JOIN users u ON u.id = d.user_id "
        "JOIN stores s ON s.id = d.store_id "
        "WHERE d.kind IN ('sale_return', 'sale_credit', 'sale_debit') AND d.at >= %s AND d.at < %s ORDER BY d.at DESC",
        between(start, end),
    ).fetchall()


@router.get("/api/returns/bill")
def bill_to_return(number: str, caller: Annotated[Caller, needs("billing.returns.edit")]):
    """Find a customer's bill by the number or barcode printed on it."""
    found = caller.db.execute(
        "SELECT id FROM documents WHERE kind = 'sale' AND number = upper(%s)", (number.strip(),)
    ).fetchone()
    if not found:
        raise HTTPException(404, f"No bill {number.strip()} at this store")
    return documents.load(caller, found["id"], "sale")


@router.get("/api/returns/{return_id}")
def one_return(return_id: UUID, caller: Annotated[Caller, needs("billing.returns.view")]):
    return documents.load(caller, return_id, "sale_return", "sale_credit", "sale_debit")


class ReturnPreview(BaseModel):
    bill_id: UUID
    lines: Annotated[list[ReturnLine], Field(min_length=1, max_length=500)]


@router.post("/api/returns/preview")
def preview_return(body: ReturnPreview, caller: Annotated[Caller, needs("billing.returns.edit")]):
    """What the goods are worth, so that the screen can show the refund before saving."""
    original = find_bill(caller, body.bill_id)
    lines, rounding = documents.lines_to_return(caller, original, {one.line: one.qty for one in body.lines})
    total = sum(line.tax.total for line in lines) + rounding
    return {"total": total, "points": points_part(caller, original, total)[0]}


def find_bill(caller: Caller, bill_id: UUID) -> dict:
    found = caller.db.execute(
        "SELECT * FROM documents WHERE id = %s AND kind = 'sale'", (bill_id,)
    ).fetchone()
    if not found:
        raise HTTPException(404, "No such bill")
    return found


@router.post("/api/returns", status_code=201)
@approvals.guarded("return", "billing.returns.edit")
def add_return(body: Return, caller: Annotated[Caller, needs("billing.returns.edit")]):
    """Take goods back. What is not refunded now comes off the customer's dues."""
    request_hash = fingerprint(body)
    if done := documents.saved_before(caller, body.id, request_hash):
        return done
    lock(caller, body.bill_id)
    original = find_bill(caller, body.bill_id)
    lines, rounding = documents.lines_to_return(
        caller, original, {one.line: one.qty for one in body.lines}
    )
    approve_refund(caller, "return", body, original, sum(line.tax.total for line in lines) + rounding)
    points, count = points_part(caller, original, sum(line.tax.total for line in lines) + rounding)
    now = datetime.now(UTC)
    saved = documents.save(caller, {
        "id": body.id, "store_id": original["store_id"], "kind": "sale_return",
        "number": documents.next_number(caller, "CN", now, original["store_id"]), "at": now,
        "party_id": original["party_id"], "party_name": original["party_name"],
        "party_gstin": original["party_gstin"], "place": original["place"],
        "gst_scheme": original["gst_scheme"], "original_id": original["id"],
        "round_off": rounding, "note": body.note, "flags": late_flags(original, lines),
        "request_hash": request_hash,
    }, lines)
    serials.give_back(
        caller, body.id, original["id"], lines, {one.line: one.serials for one in body.lines}, True
    )
    if points:
        enter(caller, original["party_id"], count, "used", amount=-points, document_id=body.id)
    give_back(caller, saved, original, body.refunds, body.credit, points)
    leave(caller, original["party_id"], lines, now)
    take_back_points(caller, original, body.id)
    return saved
