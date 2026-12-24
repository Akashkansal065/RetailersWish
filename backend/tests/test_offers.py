"""Offers, wholesale prices, credit limits and loyalty points."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest

from app.offers import best_offers

SHARED = json.loads((Path(__file__).parents[2] / "shared" / "offer_cases.json").read_text())
FLAG = "Offers differ from the current ones"


def item(name, **more):
    return {"id": name, "category": "", "brand": "", **more}


def line(name, price, pieces, wholesale=False, **more):
    return {"item": item(name, **more), "price": price, "qty": pieces * 1000, "wholesale": wholesale}


def offer(name, kind, value, items=None, **more):
    parts = [{"item_id": one, "qty": qty} for one, qty in (items or {}).items()]
    return {
        "id": name, "kind": kind, "value": value, "scope": "items" if items else "all",
        "scope_name": "", "buy": 0, "get": 0, "spend": 0, "items": parts, **more,
    }


@pytest.mark.parametrize("case", [
    # 10% off everything, 20% off soap: soap gets the better one.
    ([line("soap", 10000, 2), line("rice", 5000, 1)],
     [offer("ten", "percent", 1000), offer("soap", "percent", 2000, {"soap": 1000})],
     [[("soap", 4000)], [("ten", 500)]]),
    # A special price. A higher one than now is ignored.
    ([line("soap", 10000, 3)], [offer("p", "price", 9000), offer("q", "price", 11000)],
     [[("p", 3000)]]),
    # Buy 2 get 1 free, mixed: 4 pieces make one set, and the cheapest is free.
    ([line("a", 10000, 2), line("b", 8000, 2)], [offer("b2g1", "buy_get", 10000, buy=2, get=1)],
     [[], [("b2g1", 8000)]]),
    ([line("a", 10000, 1)], [offer("b2g1", "buy_get", 10000, buy=2, get=1)], [[]]),
    # A combo of a + 2 b for 200, twice. The third b pair is not part of it.
    ([line("a", 10000, 2), line("b", 8000, 6)], [offer("c", "combo", 20000, {"a": 1000, "b": 2000})],
     [[("c", 4615)], [("c", 7385)]]),
    # A combo is only used when it beats the offers on single items.
    ([line("a", 10000, 1), line("b", 10000, 1)],
     [offer("c", "combo", 19000, {"a": 1000, "b": 1000}), offer("half", "percent", 5000)],
     [[("half", 5000)], [("half", 5000)]]),
    # Wholesale prices get no offers on the item, but count for a large bill.
    ([line("a", 10000, 5, wholesale=True), line("b", 50000, 1)],
     [offer("ten", "percent", 1000), offer("big", "bill_amount", 9500, spend=95000)],
     [[("big", 5000)], [("ten", 5000), ("big", 4500)]]),
    ([line("a", 10000, 5)], [offer("big", "bill_percent", 500, spend=50001)], [[]]),
    # By category, whatever the capitals.
    ([line("a", 10000, 1, category="Soap"), line("b", 10000, 1)],
     [offer("cat", "percent", 1000, scope="category", scope_name="soap")], [[("cat", 1000)], []]),
])
def test_what_a_bill_gets(case):
    lines, offers, expected = case
    assert best_offers(lines, offers) == expected


def test_shared_cases():
    for case in SHARED:
        found = [[list(one) for one in per] for per in best_offers(case["lines"], case["offers"])]
        assert found == case["expected"]


def new_offer(shop, **more):
    body = {"id": str(uuid4()), "name": "Offer", "kind": "percent", "value": 1000,
            "starts": "2026-01-01", **more}
    shop.ok("POST", "/api/offers", json=body)
    return body["id"]


def flags(shop, bill):
    return shop.ok("GET", f"/api/bills/{bill['id']}")["flags"]


def test_offers_on_bills(shop):
    soap = shop.item("Soap", 10000)
    shop.ok("PATCH", "/api/business", json={"discount_limit": 0})
    shop.add("ravi")
    ravi = shop.sign_in("ravi")
    ten = new_offer(shop)
    good = shop.bill((soap, 1000, 1000), who=ravi, offers=[{"id": ten, "amount": 1000}])
    much = shop.bill((soap, 1000, 2000), who=ravi, offers=[{"id": ten, "amount": 2000}])
    typed = shop.bill((soap, 1000, 2000), who=ravi, offers=[{"id": ten, "amount": 1000}])
    assert shop.send(good, much, typed, who=ravi) == ["saved"] * 3
    assert [flags(shop, one) for one in (good, much, typed)] == [
        [], [FLAG], ["Discount above the limit"]]
    listed = shop.ok("GET", "/api/offers")[0]
    assert (listed["given"], listed["bills"]) == (4000, 3)
    data = shop.ok("GET", f"/api/counter-data?code={shop.counter}")
    assert [one["id"] for one in data["offers"]] == [ten]
    shop.ok("PATCH", f"/api/offers/{ten}", json={"active": False})
    late = shop.sell((soap, 1000, 1000), offers=[{"id": ten, "amount": 1000}])
    assert flags(shop, late) == [FLAG]
    wrong = shop.bill((soap, 1000), offers=[{"id": ten, "amount": 1}])
    unknown = shop.bill((soap, 1000, 5000), offers=[{"id": str(uuid4()), "amount": 1}])
    assert "more than the discount" in shop.send(wrong)[0]
    assert "not in this shop" in shop.send(unknown)[0]


def test_offers_that_make_no_sense(shop):
    base = {"name": "X", "starts": "2026-01-01", "value": 1000}
    for wrong in (
        {"kind": "percent", "value": 10001}, {"kind": "buy_get", "buy": 1},
        {"kind": "percent", "scope": "items"}, {"kind": "percent", "scope": "brand"},
        {"kind": "combo"}, {"kind": "percent", "ends": "2025-01-01"},
    ):
        body = base | {"id": str(uuid4())} | wrong
        assert shop.owner.post("/api/offers", json=body).status_code == 422, wrong


def test_wholesale_prices(shop):
    rice = shop.item("Rice", 10000, wholesale_price=9000, wholesale_qty=10000)
    dealer = shop.party("customer", "Dealer", wholesale=True)
    cheap = {**rice, "price": 9000}
    fine = [shop.sell((cheap, 1000), party=dealer), shop.sell((cheap, 10000)),
            shop.sell((rice, 9000))]
    wrong = [shop.sell((cheap, 9000)), shop.sell((rice, 1000), party=dealer)]
    assert [flags(shop, one) for one in fine] == [[], [], []]
    assert [flags(shop, one) for one in wrong] == [["Price differs from the item list"]] * 2


def test_credit_limits(shop):
    rice = shop.item("Rice", 10000)
    shop.add("ravi")
    ravi = shop.sign_in("ravi")
    party = shop.party("customer", "Meena", credit_limit=15000)
    data = lambda: shop.ok("GET", f"/api/counter-data?code={shop.counter}")["customers"][0]
    first = shop.sell((rice, 1000), party=party, paid=[], who=ravi)
    assert data()["credit_left"] == 5000
    second = shop.sell((rice, 1000), party=party, paid=[], who=ravi)
    cash = shop.sell((rice, 1000), party=party, who=ravi)
    owner = shop.sell((rice, 1000), party=party, paid=[])
    over = ["Above the customer's credit limit"]
    assert [flags(shop, one) for one in (first, second, cash, owner)] == [[], over, [], []]


def test_only_some_people_set_limits(shop):
    role = shop.new_role("Desk", "customers.list.edit", "customers.list.view")
    shop.ok("POST", "/api/users", json={
        "username": "desk", "name": "Desk", "role_id": role, "password": "correct horse"})
    desk = shop.sign_in("desk")
    party = shop.party("customer", "Meena", credit_limit=100)
    path = f"/api/customers/{party}"
    # Saving the form without touching the limit is fine.
    same = {"name": "Meena K", "credit_limit": 100, "wholesale": False}
    assert desk.patch(path, json=same).status_code == 204
    assert desk.patch(path, json={"credit_limit": 200}).status_code == 403
    assert desk.patch(path, json={"credit_limit": None}).status_code == 403
    more = {"id": str(uuid4()), "name": "New", "wholesale": True}
    assert desk.post("/api/customers", json=more).status_code == 403


def points(shop, party):
    return shop.ok("GET", f"/api/customers/{party}")["points"]


def test_points_are_earned_and_used(shop):
    shop.ok("PATCH", "/api/business", json={"point_spend": 10000, "point_value": 50})
    soap = shop.item("Soap", 100000)
    party = shop.party("customer", "Meena")
    bill = shop.sell((soap, 2000), party=party)
    assert points(shop, party) == 20
    shop.sell((soap, 1000))  # Nobody to give points to.
    paid = shop.bill((soap, 1000), party=party, paid=[("cash", 99000)],
                     points={"points": 20, "amount": 1000})
    assert shop.send(paid) == ["saved"]
    assert points(shop, party) == 9  # Only the money part of a bill earns points.
    assert shop.balance("customer", party) == 0
    saved = shop.ok("GET", f"/api/bills/{paid['id']}")
    assert {"method": "points", "amount": 1000, "code": None} in saved["payments"]
    assert saved["points"] == 9 and saved["flags"] == []
    # Taking half the first bill back takes half its points.
    for left in (-1, -11):
        shop.ok("POST", "/api/returns", json={
            "id": str(uuid4()), "bill_id": bill["id"], "lines": [{"line": 1, "qty": 1000}],
            "refunds": [{"method": "cash", "amount": 100000}]})
        assert points(shop, party) == left
    day = (datetime.now(UTC) + timedelta(hours=5.5)).date()
    rows = shop.ok("GET", f"/api/reports/sales?start={day}&end={day}&by=payment")
    assert {row["label"]: row["total"] for row in rows}["points"] == 1000


def test_points_that_do_not_exist_are_flagged(shop):
    shop.ok("PATCH", "/api/business", json={"point_spend": 10000, "point_value": 50})
    soap, party = shop.item("Soap", 1000), shop.party("customer", "Meena")
    many = shop.bill((soap, 1000), party=party, paid=[], points={"points": 20, "amount": 1000})
    shop.ok("POST", f"/api/customers/{party}/points",
            json={"id": str(uuid4()), "points": 30, "note": "From the old card"})
    rich = shop.bill((soap, 1000), party=party, paid=[], points={"points": 5, "amount": 1000})
    assert shop.send(rich, many) == ["saved", "saved"]
    assert flags(shop, rich) == ["The value of a point differs from the current settings"]
    assert flags(shop, many) == []
    again = shop.sell((soap, 1000), party=party, paid=[], points={"points": 20, "amount": 1000})
    assert flags(shop, again) == ["The customer did not have this many points"]
    nobody = shop.bill((soap, 1000), paid=[], points={"points": 20, "amount": 1000})
    assert "need a customer" in shop.send(nobody)[0]
    refused = shop.owner.post(f"/api/customers/{party}/points",
                              json={"id": str(uuid4()), "points": -500, "note": "x"})
    assert refused.status_code == 422
