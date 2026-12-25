"""Restocking every store together."""

from uuid import uuid4

import pytest
from test_stores import add_stock, at, person, two  # noqa: F401


@pytest.fixture
def three(two):  # noqa: F811
    two.third = two.ok("POST", "/api/stores", json={"name": "Airport"})["id"]
    return two


def plan(shop, days=30):
    found = shop.ok("GET", f"/api/restock?days={days}")
    return ([(m["name"], m["from_name"], m["to_name"], m["qty"]) for m in found["moves"]],
            [(b["name"], b["store"], b["qty"], b["wait"]) for b in found["buys"]])


def main_name(shop):
    return shop.ok("GET", "/api/me")["stores"][0]["name"]


def test_spare_goods_move_before_anything_is_bought(three):
    main = main_name(three)
    soap = three.item("Soap", low_stock=5000)  # Every store should hold 10.
    add_stock(three, soap, three.first, 16000)
    add_stock(three, soap, three.second, 3000)
    assert plan(three) == ([("Soap", main, "Airport", 6000)], [("Soap", "Airport", 4000, 0), ("Soap", "Station Road", 7000, 0)])
    add_stock(three, soap, three.first, 20000)
    moves, buys = plan(three)
    assert sorted(moves) == [("Soap", main, "Airport", 10000), ("Soap", main, "Station Road", 7000)]
    assert buys == []


def test_the_store_that_sells_faster_comes_first_and_one_giver_is_enough(three):
    soap = three.item("Soap")
    for store, qty in ((three.first, 30000), (three.second, 8000), (three.third, 0)):
        if qty:
            add_stock(three, soap, store, qty)
    cashier = person(three, "ravi", "Cashier", three.third)
    add_stock(three, soap, three.third, 6000)
    three.sell((soap, 6000), who=cashier)
    # Six sold in a month. The other stores sold none, and the one with 8 can give all 6.
    assert plan(three) == ([("Soap", "Station Road", "Airport", 6000)], [])
    assert plan(three, 60) == ([("Soap", main_name(three), "Airport", 12000)], [])


def test_requests_and_orders_are_made_and_counted_as_coming(three):
    supplier = three.party("supplier", "HUL")
    soap = three.item("Soap", low_stock=5000)
    add_stock(three, soap, three.first, 15000)
    add_stock(three, soap, three.second, 12000)
    found = three.ok("GET", "/api/restock")
    (buy,) = found["buys"]
    assert [move["qty"] for move in found["moves"]] == [5000, 2000]
    assert (buy["qty"], buy["supplier_id"]) == (3000, None)
    body = {
        "id": str(uuid4()),
        "moves": [{key: move[key] for key in ("item_id", "from_store", "to_store", "qty")}
                  for move in found["moves"]],
        "buys": [{"item_id": soap["id"], "store_id": three.third, "supplier_id": supplier, "qty": buy["qty"], "price": 4000}],
    }
    for _ in range(2):
        made = three.ok("POST", "/api/restock", json=body)
        assert made["requests"] == 2 and len(made["orders"]) == 1
    assert len(three.ok("GET", "/api/stock-requests?start=2020-01-01&end=2020-01-02")) == 2
    (order,) = three.ok("GET", "/api/orders?start=2020-01-01&end=2020-01-02")
    assert order["store"] == "Airport" and order["total"] == buy["qty"] * 4
    assert plan(three) == ([], [])
    assert all(row["name"] != "Soap" for row in three.ok("GET", "/api/orders/suggestions", **at(three.third)))


def test_goods_kept_for_customers_are_not_spare_and_orders_have_a_smallest_size(two):  # noqa: F811
    soap = two.item("Soap", low_stock=1000, order_min=24_000)
    add_stock(two, soap, two.first, 6000)
    body = {"id": str(uuid4()), "kind": "order", "party_id": two.party("customer", "Ram"), "hold": True,
            "lines": [{"item_id": soap["id"], "qty": 4000, "price": 10_000}]}
    two.ok("POST", "/api/sale-orders", **at(two.first), json=body)
    # Of six, four are kept. The two that are left are what the first store needs itself.
    assert plan(two) == ([], [("Soap", "Station Road", 24_000, 0)])


def test_one_store_can_take_in_the_goods_for_all(three):
    supplier = three.party("supplier", "HUL")
    soap = three.item("Soap", low_stock=5000)
    add_stock(three, soap, three.first, 10000)
    three.ok("POST", "/api/restock", json={"id": str(uuid4()), "buys": [
        {"item_id": soap["id"], "store_id": three.first, "supplier_id": supplier, "qty": 10000} for _ in range(2)]})
    (order,) = three.ok("GET", "/api/orders?start=2020-01-01&end=2020-01-02")
    assert three.ok("GET", f"/api/orders/{order['id']}")["lines"][0]["qty"] == 20000
    moves, buys = plan(three)  # Nothing more to buy. The goods are shared once they are there.
    assert moves == [] and sorted(buys) == [("Soap", "Airport", 0, 10000), ("Soap", "Station Road", 0, 10000)]


def test_expired_goods_are_not_spare(two):  # noqa: F811
    syrup = two.item("Syrup", low_stock=1000, tracks_batches=True)
    supplier = two.party("supplier", "HUL")
    two.ok("POST", "/api/purchases", **at(two.first), json={
        "id": str(uuid4()), "supplier_id": supplier, "supplier_ref": "1", "supplier_date": "2026-01-01", "total": 90000,
        "lines": [{"item_id": syrup["id"], "qty": 9000, "price": 10000, "gst_bp": 0,
                   "batch": {"number": "A", "expires": "2026-01-31"}}]})
    moves, buys = plan(two)
    assert moves == [] and len(buys) == 2


def test_one_store_people_cannot_restock_all_stores(two):  # noqa: F811
    assert person(two, "ravi", "Manager", two.second).get("/api/restock").status_code == 403
    soap = two.item("Soap")
    two.new_role("Planner", "stock.restock.edit")
    two.add("neha", "Planner")
    body = {"id": str(uuid4()), "moves": [
        {"item_id": soap["id"], "from_store": two.first, "to_store": two.second, "qty": 1000}]}
    assert two.sign_in("neha").post("/api/restock", json=body).status_code == 403
