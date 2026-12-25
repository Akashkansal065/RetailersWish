"""Offers: money off some items, buy some and get some, combos, and money off a large bill.

The counter works them out without internet, in frontend/src/offers.ts. best_offers here
must give the same answers, and shared/offer_cases.json checks both. It is only used to
notice a bill whose offers look wrong.
"""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, Field, StringConstraints, model_validator

from app.core import IST, Caller, lock, needs, today, update
from app.fields import MAX_AMOUNT, Name, Qty, _tidy
from app.taxes import divide, times

router = APIRouter()


class OfferItem(BaseModel):
    item_id: UUID
    qty: Qty = 1000


class NewOffer(BaseModel):
    id: UUID
    name: Name
    kind: Literal["percent", "price", "buy_get", "combo", "bill_percent", "bill_amount", "other_free"]
    scope: Literal["items", "category", "brand", "all"] = "all"
    scope_name: Annotated[str, Field(max_length=60)] = ""
    value: Annotated[int, Field(ge=0, le=MAX_AMOUNT)]
    buy: Annotated[int, Field(ge=0, le=1000)] = 0
    get: Annotated[int, Field(ge=0, le=1000)] = 0
    spend: Annotated[int, Field(ge=0, le=MAX_AMOUNT)] = 0
    least: Annotated[int, Field(ge=0, le=1_000_000_000)] = 0  # of all the items it covers together
    starts: date
    ends: date | None = None
    items: Annotated[list[OfferItem], Field(max_length=2000)] = []
    gift_id: UUID | None = None  # the other item that is free, or cheaper
    level_id: UUID | None = None  # only for members of this level
    # Only bills on which the cashier enters this code get the offer.
    code: Annotated[str, _tidy(str.upper), StringConstraints(pattern=r"^([A-Z0-9-]{3,20})?$")] = ""
    max_uses: Annotated[int, Field(ge=1, le=10_000_000)] | None = None

    @model_validator(mode="after")
    def fits_together(self):
        if self.kind in ("percent", "buy_get", "bill_percent", "other_free") and not 0 < self.value <= 10000:
            raise ValueError("the percentage must be from 0.01 to 100")
        if self.kind == "bill_amount" and not self.value:
            raise ValueError("enter the amount off")
        if self.kind == "buy_get" and not (self.buy and self.get):
            raise ValueError("enter how many to buy and how many to get")
        if (self.kind == "other_free") != bool(self.gift_id):
            raise ValueError("choose the item that is free")
        if self.kind == "other_free" and not (self.get and bool(self.buy) != bool(self.spend)):
            raise ValueError("enter how many are free, and how many to buy or for how much")
        if self.kind.startswith("bill") or self.kind == "combo":
            self.scope = "items" if self.kind == "combo" else "all"
        if self.kind == "combo" and sum(one.qty for one in self.items) < 2000:
            raise ValueError("a combo needs at least two pieces")
        if self.scope == "items" and not self.items:
            raise ValueError("choose the items")
        if self.scope != "items":
            self.items = []
        if self.scope in ("category", "brand") and not self.scope_name.strip():
            raise ValueError(f"choose the {self.scope}")
        if self.ends and self.ends < self.starts:
            raise ValueError("the last day is before the first day")
        if self.max_uses and not self.code:
            raise ValueError("only an offer with a code can have a limit")
        if self.least and self.kind not in ("percent", "price"):
            raise ValueError("a least quantity fits only money off items")
        return self


class OfferEdit(BaseModel):
    name: Name = None
    ends: date | None = None
    active: bool = None


OFFERS = (
    "SELECT o.id, o.name, o.kind, o.scope, o.scope_name, o.value, o.buy, o.get, o.spend, o.least, o.gift_id, "
    "       o.starts, o.ends, o.active, o.level_id, o.code, o.max_uses, "
    "       CASE WHEN o.max_uses IS NOT NULL THEN (SELECT count(*) FROM document_offers u WHERE u.offer_id = o.id) END AS used, coalesce((SELECT json_agg(json_build_object("
    "         'item_id', i.item_id, 'qty', i.qty) ORDER BY i.item_id) "
    "         FROM offer_items i WHERE i.offer_id = o.id), '[]') AS items "
)


def running(caller: Caller, first: date, last: date | None = None) -> list[dict]:
    """The offers on a day, or those that start or still run in a period."""
    return caller.db.execute(
        OFFERS + "FROM offers o WHERE o.active AND o.starts <= %s "
        "AND (o.ends IS NULL OR o.ends >= %s) ORDER BY o.id", (last or first, first),
    ).fetchall()


@router.get("/api/offers")
def offers(caller: Annotated[Caller, needs("billing.offers.view")]):
    return caller.db.execute(
        OFFERS + ", coalesce(sum(u.amount), 0)::bigint AS given, count(u.offer_id) AS bills "
        "FROM offers o LEFT JOIN (document_offers u JOIN documents d ON d.id = u.document_id) "
        "  ON u.offer_id = o.id GROUP BY o.id ORDER BY o.starts DESC, o.name"
    ).fetchall()


@router.post("/api/offers", status_code=204)
def add_offer(body: NewOffer, caller: Annotated[Caller, needs("billing.offers.edit")]):
    lock(caller, body.id)
    if caller.db.execute("SELECT 1 FROM offers WHERE id = %s", (body.id,)).fetchone():
        return
    if body.level_id and not caller.db.execute(
        "SELECT 1 FROM member_levels WHERE id = %s", (body.level_id,)
    ).fetchone():
        raise HTTPException(404, "No such member level")
    if body.gift_id and not caller.db.execute("SELECT 1 FROM items WHERE id = %s", (body.gift_id,)).fetchone():
        raise HTTPException(404, "No such item")
    values = body.model_dump(exclude={"items"}) | {"business_id": caller.business_id}
    try:
        caller.db.execute(
            f"INSERT INTO offers ({', '.join(values)}) VALUES ({', '.join(['%s'] * len(values))})",
            list(values.values()),
        )
    except UniqueViolation:
        raise HTTPException(409, "Another offer already has this code") from None
    with caller.db.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO offer_items VALUES (%s, %s, %s, %s)",
            [(caller.business_id, body.id, one.item_id, one.qty) for one in body.items],
        )


@router.patch("/api/offers/{offer_id}", status_code=204)
def edit_offer(
    offer_id: UUID, body: OfferEdit, caller: Annotated[Caller, needs("billing.offers.edit")]
):
    offer = caller.db.execute("SELECT starts FROM offers WHERE id = %s", (offer_id,)).fetchone()
    if offer and body.ends and body.ends < offer["starts"]:
        raise HTTPException(422, "The last day is before the first day")
    try:
        update(caller, "offers", offer_id, body)
    except UniqueViolation:
        raise HTTPException(409, "Another offer already has this code") from None


# ---- Working out what a bill gets ----


def wholesale_for(item: dict, qty: int, customer: bool) -> bool:
    """Whether this many of an item go at its wholesale price."""
    price, enough = item["wholesale_price"], item["wholesale_qty"]
    return price is not None and (customer or (enough is not None and qty >= enough))


def price_for(
    item: dict, qty: int, usual: int, wholesale: bool, price_list: dict | None
) -> tuple[int, bool]:
    """What this customer pays for one, and whether that is a trade price, which no offer
    lowers further. usual is the price of the batch or the item."""
    if price_list:
        own = price_list["items"].get(str(item["id"]))
        if own is not None:
            return own, True
        base = usual
        if price_list["base"] == "wholesale" and item["wholesale_price"] is not None:
            base = item["wholesale_price"]
        return base - share(base, price_list["less_bp"], 10000), True
    if wholesale_for(item, qty, wholesale):
        return item["wholesale_price"], True
    return usual, False


def free_for(item: dict, qty: int) -> int:
    """The free pieces that come with this many, for a scheme such as 10 + 1."""
    if not item["scheme_buy"]:
        return 0
    return qty // (item["scheme_buy"] * 1000) * item["scheme_free"] * 1000


def share(amount: int, part: int, whole: int) -> int:
    return divide(amount * part, whole) if whole else 0


def covers(offer: dict, item: dict) -> bool:
    if offer["scope"] == "items":
        return any(str(one["item_id"]) == str(item["id"]) for one in offer["items"])
    if offer["scope"] == "all":
        return True
    return item[offer["scope"]].strip().lower() == offer["scope_name"].strip().lower()


def _group(offer: dict, lines: list[dict], free: list[int]) -> dict[int, int]:
    """What a buy-and-get offer or a combo takes off each of the lines it uses."""
    used = [i for i in free if covers(offer, lines[i]["item"])]
    if offer["kind"] == "buy_get":
        pieces = {i: lines[i]["qty"] // 1000 for i in used}
        left = sum(pieces.values()) // (offer["buy"] + offer["get"]) * offer["get"]
        if not left:
            return {}
        off = {}
        for i in sorted(used, key=lambda i: (lines[i]["price"], i)):  # The cheapest are free.
            count = min(left, pieces[i])
            left -= count
            off[i] = share(lines[i]["price"] * count, offer["value"], 10000)
        return off
    if offer["kind"] == "other_free":
        gifts = [i for i in free if str(lines[i]["item"]["id"]) == str(offer["gift_id"])]
        if offer["spend"]:
            used = []
            worth = sum(times(line["price"], line["qty"]) for i, line in enumerate(lines) if i not in gifts)
            left = offer["get"] if worth >= offer["spend"] else 0
        else:
            used = [i for i in used if i not in gifts]
            left = sum(lines[i]["qty"] // 1000 for i in used) // offer["buy"] * offer["get"]
        if not left or not gifts:
            return {}
        off = dict.fromkeys(used, 0)
        for i in gifts:
            count = min(left, lines[i]["qty"] // 1000)
            left -= count
            off[i] = share(lines[i]["price"] * count, offer["value"], 10000)
        return off
    parts = {str(one["item_id"]): one["qty"] for one in offer["items"]}
    have = {str(lines[i]["item"]["id"]): i for i in used}
    if len(have) < len(parts):
        return {}
    sets = min(lines[have[item]]["qty"] // qty for item, qty in parts.items())
    worth = {i: times(lines[i]["price"], parts[item] * sets) for item, i in have.items()}
    full = sum(worth.values())
    off = full - offer["value"] * sets
    if not sets or off <= 0:
        return {}
    return _spread(off, {i: worth[i] for i in sorted(worth)})


def _spread(amount: int, over: dict[int, int]) -> dict[int, int]:
    """Divide an amount in proportion, so that the parts add up to it."""
    whole, up_to, parts = sum(over.values()), 0, {}
    for i, worth in over.items():
        before = share(amount, up_to, whole)
        up_to += worth
        parts[i] = share(amount, up_to, whole) - before
    return parts


def best_offers(lines: list[dict], offers: list[dict]) -> list[list[tuple[str, int]]]:
    """For each line, which offers apply and how much each takes off.

    A line has item (with id, category and brand), price, qty, and wholesale, which gets no
    line offer. Each line gets one offer: the best for that line alone, unless a group offer
    saves the customer more on all the lines it uses. Then the best offer on the whole bill.
    """
    gross = [times(line["price"], line["qty"]) for line in lines]
    enough = {
        str(offer["id"]) for offer in offers if sum(
            line["qty"] for line in lines if not line["wholesale"] and covers(offer, line["item"])) >= offer.get("least", 0)
    }
    single: list[tuple[str, int] | None] = []
    for line, amount in zip(lines, gross, strict=True):
        best = None
        for offer in offers:
            if line["wholesale"] or offer["kind"] not in ("percent", "price"):
                continue
            if str(offer["id"]) not in enough or not covers(offer, line["item"]):
                continue
            if offer["kind"] == "percent":
                off = share(amount, offer["value"], 10000)
            else:
                off = amount - times(offer["value"], line["qty"])
            if off > (best[1] if best else 0):
                best = (str(offer["id"]), off)
        single.append(best)

    result: list[list[tuple[str, int]]] = [[] for _ in lines]
    free = [i for i, line in enumerate(lines) if not line["wholesale"]]
    groups = [offer for offer in offers if offer["kind"] in ("buy_get", "combo", "other_free")]
    while groups:
        chosen, most = None, 0
        for offer in groups:
            off = _group(offer, lines, free)
            gain = sum(off.values()) - sum(single[i][1] for i in off if single[i])
            if gain > most:
                chosen, most = (offer, off), gain
        if not chosen:
            break
        offer, off = chosen
        for i, amount in off.items():
            single[i] = None
            if amount:
                result[i].append((str(offer["id"]), amount))
        free = [i for i in free if i not in off]
    for i, one in enumerate(single):
        if one:
            result[i].append(one)

    nets = [amount - sum(off for _, off in result[i]) for i, amount in enumerate(gross)]
    net, best, most = sum(nets), None, 0
    for offer in offers:
        if offer["kind"].startswith("bill") and net >= offer["spend"]:
            off = share(net, offer["value"], 10000) if offer["kind"] == "bill_percent" else min(
                offer["value"], net
            )
            if off > most:
                best, most = str(offer["id"]), off
    if best:
        for i, amount in _spread(most, dict(enumerate(nets))).items():
            if amount:
                result[i].append((best, amount))
    return result


def for_member(offers: list[dict], customer: dict | None, day: date) -> list[dict]:
    """Leaves out the offers of member levels that this customer does not have on this day."""
    level = customer and (not customer["member_until"] or customer["member_until"] >= day) and customer["level_id"]
    return [one for one in offers if not one["level_id"] or one["level_id"] == level]


def offers_problem(
    caller: Caller, claimed: dict[UUID, int], lines: list[dict], at: datetime, customer: dict | None = None, coupon: str = "",
) -> str:
    """Whether the counter gave more than the offers of that day allow."""
    if not claimed:
        return ""
    day = at.astimezone(IST).date()
    now = [one for one in running(caller, day) if one["code"] in ("", coupon)]
    if any(one["id"] in claimed and one["max_uses"] and one["used"] >= one["max_uses"] for one in now):
        return "The coupon was used too often"
    allowed = best_offers(lines, for_member(now, customer, day))
    most = sum(amount for line in allowed for _, amount in line)
    return "" if sum(claimed.values()) <= most else "Offers differ from the current ones"


def for_counter(caller: Caller) -> list[dict]:
    """Offers for the coming month, so that a counter without internet still starts and
    ends them on the right day."""
    day = today()
    return running(caller, day, date.fromordinal(day.toordinal() + 31))
