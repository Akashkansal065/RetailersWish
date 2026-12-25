"""Counting by batch, gas and by-products in the cost, recalls through what was made, and cases."""

from uuid import uuid4

import pytest


def buy(shop, item, qty, price, batch=None, supplier=None):
    line = {"item_id": item["id"], "qty": qty, "price": price, "gst_bp": 0}
    if batch:
        line["batch"] = {"number": batch, "expires": "2030-12-31"}
    total = round(qty * price / 1000)
    shop.ok("POST", "/api/purchases", json={"id": str(uuid4()), "supplier_id": supplier or shop.party("supplier", f"S{uuid4().hex[:6]}"),
                                            "supplier_ref": uuid4().hex[:8], "supplier_date": "2026-10-01", "total": total, "lines": [line]})


def batches(shop):
    return {row["number"]: row for row in shop.ok("GET", "/api/batches")}


def start(shop):
    count = str(uuid4())
    shop.ok("POST", "/api/counts", json={"id": count, "name": "Shelf"})

    def scan(item, qty, batch=None):
        return shop.owner.post(f"/api/counts/{count}/entries", json=[{"id": str(uuid4()), "item_id": item["id"], "qty": qty, "batch_id": batch}])
    return count, scan


@pytest.fixture
def syrup(shop):
    item = shop.item("Syrup", tracks_batches=True)
    for number, qty in (("A", 10000), ("B", 5000), ("C", 3000)):
        buy(shop, item, qty, 1000, number)
    return item


def test_a_count_by_batch_corrects_each_batch(shop, syrup):
    count, scan = start(shop)
    ids = {number: row["id"] for number, row in batches(shop).items()}
    assert scan(syrup, 8000, ids["A"]).status_code == 204
    assert scan(syrup, 6000, ids["B"]).status_code == 204
    assert scan(shop.item("Other"), 1000, ids["A"]).status_code == 422
    found = shop.ok("GET", f"/api/counts/{count}")
    assert {(one["batch"], one["counted"], one["expected"]) for one in found["lines"]} == {("A", 8000, 10000), ("B", 6000, 5000)}
    assert [(one["batch"], one["expected"]) for one in found["missed"]] == [("C", 3000)]
    shop.ok("POST", f"/api/counts/{count}/finish", json={"missed_are_gone": True})
    assert {number: row["qty"] for number, row in batches(shop).items() if row["qty"]} == {"A": 8000, "B": 6000}
    done = shop.ok("GET", f"/api/counts/{count}")
    assert {(one["batch"], one["counted"], one["expected"]) for one in done["lines"]} == {("A", 8000, 10000), ("B", 6000, 5000)}


def test_the_rest_of_an_item_never_comes_out_of_a_batch_that_was_counted(shop, syrup):
    count, scan = start(shop)
    scan(syrup, 10000, batches(shop)["A"]["id"])
    scan(syrup, 4000)  # B and C together, where 8 should be
    assert {(one["batch"], one["expected"]) for one in shop.ok("GET", f"/api/counts/{count}")["lines"]} == {("A", 10000), (None, 8000)}
    shop.ok("POST", f"/api/counts/{count}/finish", json={"missed_are_gone": True})
    left = {number: row["qty"] for number, row in batches(shop).items() if row["qty"]}
    assert left["A"] == 10000 and sum(left.values()) == 14000


def test_a_scan_that_moves_to_a_batch_leaves_no_zero_behind(shop, syrup):
    count, _ = start(shop)
    ids = {number: row["id"] for number, row in batches(shop).items()}
    for qty, batch, moved in ((1000, None, False), (-1000, None, True), (1000, ids["A"], False), (-1000, ids["A"], True), (5000, ids["B"], False)):
        shop.ok("POST", f"/api/counts/{count}/entries", json=[
            {"id": str(uuid4()), "item_id": syrup["id"], "qty": qty, "batch_id": batch, "moved": moved}])
    found = shop.ok("GET", f"/api/counts/{count}")
    assert [(one["batch"], one["counted"]) for one in found["lines"]] == [("B", 5000)]
    assert [one["batch"] for one in found["missed"]] == ["A", "C"]
    shop.ok("POST", f"/api/counts/{count}/finish", json={})
    assert shop.stock()["Syrup"] == 18000


def test_a_count_without_batches_works_as_before(shop, syrup):
    count, scan = start(shop)
    scan(syrup, 17000)
    shop.ok("POST", f"/api/counts/{count}/finish", json={"missed_are_gone": True})
    assert shop.stock()["Syrup"] == 17000


def cost(shop, name):
    return next(row for row in shop.ok("GET", "/api/items") if row["name"] == name)["avg_cost"]


def worth(shop):
    stock = shop.stock()
    return round(sum(stock[row["name"]] * (row["avg_cost"] or 0) for row in shop.ok("GET", "/api/items")) / 1000)


def test_gas_and_by_products_are_in_the_cost_of_what_is_made(shop):
    milk, paneer, whey = shop.item("Milk"), shop.item("Paneer", price=50000), shop.item("Whey", price=2000)
    buy(shop, milk, 10000, 5000)
    shop.ok("PUT", f"/api/items/{paneer['id']}/recipe", json={
        "id": str(uuid4()), "kind": "made", "makes": 2000, "lines": [{"item_id": milk["id"], "qty": 10000}], "other_cost": 6000})
    assert shop.ok("GET", "/api/recipes")[0]["other_cost"] == 6000
    stock, made = worth(shop), str(uuid4())
    body = {"id": made, "item_id": paneer["id"], "qty": 2000, "lines": [{"item_id": milk["id"], "qty": 10000}], "other_cost": 6000,
            "by_products": [{"item_id": whey["id"], "qty": 8000, "value": 8000}]}
    much = {**body, "id": str(uuid4()), "by_products": [{"item_id": whey["id"], "qty": 8000, "value": 80000}]}
    assert shop.owner.post("/api/productions", json=much).status_code == 422
    shop.ok("POST", "/api/productions", json=body)
    # 500 of milk and 60 of gas, less 80 of whey, is 480 for two.
    assert (cost(shop, "Paneer"), cost(shop, "Whey")) == (24000, 1000)
    assert worth(shop) == stock + 6000
    shop.ok("POST", f"/api/productions/{made}/undo")
    assert {name: qty for name, qty in shop.stock().items() if qty} == {"Milk": 10000}
    assert worth(shop) == stock


def test_a_recall_finds_who_bought_what_was_made_from_the_batch(shop):
    flour, cake = shop.item("Flour", tracks_batches=True), shop.item("Cake", tracks_batches=True)
    buy(shop, flour, 10000, 1000, "F1")
    made = str(uuid4())
    shop.ok("POST", "/api/productions", json={"id": made, "item_id": cake["id"], "qty": 4000,
                                              "lines": [{"item_id": flour["id"], "qty": 2000}], "batch": {"number": "K1", "expires": "2030-01-01"}})
    meena = shop.party("customer", "Meena")
    bill = shop.sell((cake, 1000), party=meena, party_name="Meena")
    [found] = shop.ok("GET", f"/api/batches/{batches(shop)['F1']['id']}/sales")
    assert (found["number"], found["customer"], found["made_into"]) == (bill["number"], "Meena", "Cake, K1")
    assert shop.ok("GET", f"/api/batches/{batches(shop)['K1']['id']}/sales")[0]["made_into"] is None


def test_the_unit_and_the_batches_stay_while_there_is_stock(shop, syrup):
    path = f"/api/items/{syrup['id']}"
    assert shop.owner.patch(path, json={"unit": "BOX"}).status_code == 409
    assert shop.owner.patch(path, json={"tracks_batches": False}).status_code == 409
    shop.ok("PATCH", path, json={"name": "Cough syrup"})
    shop.ok("PATCH", f"/api/items/{shop.item('New')['id']}", json={"unit": "BOX"})


def test_orders_are_suggested_in_whole_cases(shop):
    shop.item("Soap", low_stock=10000, case_size=12)
    [row] = shop.ok("GET", "/api/orders/suggestions")
    assert row["suggested"] == 24000
