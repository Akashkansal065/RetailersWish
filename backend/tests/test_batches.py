"""Batches with expiry dates, serial numbers, and stock counts."""

from datetime import timedelta
from uuid import uuid4

from app.core import today

MONTH = str(today() + timedelta(days=30))
YEAR = str(today() + timedelta(days=365))
PAST = str(today() - timedelta(days=1))


def buy(shop, *lines, ref=None, expect=201):
    if not hasattr(shop, "supplier"):
        shop.supplier = shop.party("supplier", "Gupta")
    rows = [{"item_id": item["id"], "qty": qty, "price": 1000, "gst_bp": 0, **more}
            for item, qty, more in lines]
    body = {"id": str(uuid4()), "supplier_id": shop.supplier, "supplier_ref": ref or uuid4().hex,
            "supplier_date": str(today()), "lines": rows, "total": sum(q for _, q, _ in lines)}
    reply = shop.owner.post("/api/purchases", json=body)
    assert reply.status_code == expect, reply.text
    return body if expect == 201 else reply.json()["detail"]


def batches(shop):
    return {row["number"]: row["qty"] for row in shop.ok("GET", "/api/batches")}


def give_back(shop, bill, qty, **more):
    shop.ok("POST", "/api/returns", json={
        "id": str(uuid4()), "bill_id": bill["id"], "lines": [{"line": 1, "qty": qty, **more}],
        "refunds": [{"method": "cash", "amount": 100 * qty // 1000 * 100}]})


def milk_shop(shop):
    milk = shop.item("Milk", 10000, tracks_batches=True)
    buy(shop, (milk, 5000, {"batch": {"number": "LATE", "expires": YEAR}}),
        (milk, 2000, {"batch": {"number": "SOON", "expires": MONTH}}),
        (milk, 4000, {"batch": {"number": "OLD", "expires": PAST}}))
    return milk


def test_first_to_expire_goes_first_and_comes_back(shop):
    milk = milk_shop(shop)
    first = shop.sell((milk, 3000))
    assert batches(shop) == {"LATE": 4000, "OLD": 4000}
    assert shop.ok("GET", f"/api/bills/{first['id']}")["lines"][0]["batch"] == "LATE, SOON"
    give_back(shop, first, 2000)
    give_back(shop, first, 1000)
    assert batches(shop) == {"LATE": 5000, "SOON": 2000, "OLD": 4000}
    # Two lines of one bill do not take the same pieces twice. Expired goods go last.
    shop.sell((milk, 6000), (milk, 2000))
    assert batches(shop) == {"OLD": 3000}
    shop.sell((milk, 5000))  # Two more than there are.
    assert batches(shop) == {} and shop.stock() == {"Milk": -2000}


def test_a_chosen_batch_has_its_own_price(shop):
    milk = shop.item("Milk", 10000, tracks_batches=True)
    buy(shop, (milk, 5000, {"batch": {"number": "A", "expires": MONTH}}))
    buy(shop, (milk, 5000, {"batch": {"number": "B", "expires": YEAR}, "new_price": 12000}))
    code = shop.bill((milk, 1000))["counter"]
    data = {row["number"]: row for row in shop.ok("GET", f"/api/counter-data?code={code}")["batches"]}
    assert (data["A"]["price"], data["B"]["price"]) == (10000, 12000)
    old = shop.bill((milk, 1000))
    old["lines"][0]["batch_id"] = data["A"]["id"]
    new = shop.bill(({**milk, "price": 12000}, 1000))
    new["lines"][0]["batch_id"] = data["B"]["id"]
    wrong = shop.bill((milk, 1000))
    wrong["lines"][0]["batch_id"] = str(uuid4())
    replies = shop.send(old, new, wrong)
    assert replies[:2] == ["saved", "saved"] and "does not belong" in replies[2]
    assert [shop.ok("GET", f"/api/bills/{one['id']}")["flags"] for one in (old, new)] == [[], []]
    assert batches(shop) == {"A": 4000, "B": 4000}


def test_correcting_one_batch(shop):
    milk = milk_shop(shop)
    old = next(row for row in shop.ok("GET", "/api/batches") if row["number"] == "OLD")
    body = {"id": str(uuid4()), "item_id": milk["id"], "reason": "Expired"}
    for _ in range(2):
        shop.ok("POST", "/api/stock/corrections", json=body | {"counted": 1000, "batch_id": old["id"]})
    assert batches(shop) == {"LATE": 5000, "SOON": 2000, "OLD": 1000}
    # Without a batch, the first to expire go first, in one correction over two batches.
    body = body | {"id": str(uuid4()), "change": -3000}
    for _ in range(2):
        shop.ok("POST", "/api/stock/corrections", json=body)
    assert batches(shop) == {"LATE": 4000, "OLD": 1000}
    shop.ok("PATCH", f"/api/batches/{old['id']}", json={"expires": YEAR})
    again = buy(shop, (milk, 1000, {"batch": {"number": "old", "expires": PAST}}), expect=409)
    assert "already entered" in again


def test_batches_travel_with_a_transfer(shop):
    milk = milk_shop(shop)
    here = shop.ok("GET", "/api/stores")[0]["id"]
    shop.ok("POST", "/api/stores", json={"name": "Two"})
    there = next(s["id"] for s in shop.ok("GET", "/api/stores") if s["id"] != here)
    move = str(uuid4())
    shop.ok("POST", "/api/transfers", headers={"X-Store": here}, json={
        "id": move, "to_store": there, "lines": [{"item_id": milk["id"], "qty": 3000}]})
    shop.ok("POST", f"/api/transfers/{move}/receive", json={"lines": [{"line": 1, "qty": 3000}]})
    rows = shop.ok("GET", "/api/batches", headers={"X-Store": there})
    assert {row["number"]: row["qty"] for row in rows} == {"SOON": 2000, "LATE": 1000}


def phone_shop(shop):
    phone = shop.item("Phone", 10000, tracks_serials=True, warranty_months=12)
    bought = buy(shop, (phone, 3000, {"serials": ["A1", "A2", "A3"]}))
    return phone, bought


def with_serials(bill, *numbers):
    bill["lines"][0]["serials"] = list(numbers)
    return bill


def test_serial_numbers_from_purchase_to_return(shop):
    phone, bought = phone_shop(shop)
    assert "one serial number for each" in buy(shop, (phone, 2000, {"serials": ["B1"]}), expect=422)
    assert "listed twice" in buy(shop, (phone, 2000, {"serials": ["B1", "b1"]}), expect=422)
    assert "already in stock" in buy(shop, (phone, 1000, {"serials": ["a1"]}), expect=409)
    party = shop.party("customer", "Meena", phone="98100 00000")
    bill = with_serials(shop.bill((phone, 2000), party=party), "A1", "A2")
    assert shop.send(bill) == ["saved"]
    saved = shop.ok("GET", f"/api/bills/{bill['id']}")
    assert saved["flags"] == [] and saved["lines"][0]["serials"] == ["A1", "A2"]
    story = shop.ok("GET", "/api/serials?number=a1")
    assert [row["kind"] for row in story] == ["sale", "purchase"]
    assert story[0]["phone"] == "98100 00000"
    assert story[0]["warranty"][:4] == str(today().year + 1)
    code = shop.counter
    left = shop.ok("GET", f"/api/counter-data?code={code}")["serials"]
    assert [row["number"] for row in left] == ["A3"]

    wrong = {"id": str(uuid4()), "bill_id": bill["id"], "refunds": [{"method": "cash", "amount": 10000}]}
    for serials in ([], ["A3"]):
        lines = [{"line": 1, "qty": 1000, "serials": serials}]
        assert shop.owner.post("/api/returns", json=wrong | {"lines": lines}).status_code == 422
    give_back(shop, bill, 1000, serials=["a2"])
    assert shop.ok("GET", f"/api/bills/{bill['id']}")["lines"][0]["serials"] == ["A1"]
    give_back(shop, bill, 1000)  # Only one is left, so it is clear which.
    # A1 was sold and came back, so it can go back to the supplier.
    shop.ok("POST", "/api/purchase-returns", json={
        "id": str(uuid4()), "purchase_id": bought["id"],
        "lines": [{"line": 1, "qty": 1000, "serials": ["A1"]}]})
    left = shop.ok("GET", f"/api/counter-data?code={code}")["serials"]
    assert sorted(row["number"] for row in left) == ["A2", "A3"]


def test_wrong_serial_numbers_are_flagged(shop):
    phone, _ = phone_shop(shop)
    once, twice, none = (shop.bill((phone, 1000)) for _ in range(3))
    assert shop.send(with_serials(once, "A1"), with_serials(twice, "A1"), none) == ["saved"] * 3
    flags = [shop.ok("GET", f"/api/bills/{one['id']}")["flags"] for one in (once, twice, none)]
    assert flags == [[], ["Serial number A1 was not in stock"],
                     ["Phone was sold without all its serial numbers"]]


def test_serial_numbers_from_before(shop):
    phone, _ = phone_shop(shop)
    soap = shop.item("Soap")
    body = {"item_id": phone["id"], "numbers": ["Z1", "A1"], "came_in": True, "note": "Old stock"}
    for _ in range(2):
        shop.ok("POST", "/api/serials", json=body)
    assert len(shop.ok("GET", "/api/serials?number=z1")) == 1
    assert len(shop.ok("GET", "/api/serials?number=A1")) == 1
    assert shop.owner.post("/api/serials", json=body | {"item_id": soap["id"]}).status_code == 422


def test_a_stock_count_while_the_shop_is_open(shop):
    soap, rice, _salt = (shop.item(name, cost=500, opening=10000) for name in ("Soap", "Rice", "Salt"))
    count = str(uuid4())
    path = f"/api/counts/{count}"
    shop.ok("POST", "/api/counts", json={"id": count, "name": "Shelf 1"})

    def scan(item, qty):
        entry = [{"id": str(uuid4()), "item_id": item["id"], "qty": qty}]
        for _ in range(2):
            shop.ok("POST", f"{path}/entries", json=entry)

    scan(soap, 4000)
    scan(soap, 4000)
    scan(rice, 12000)
    shop.sell((soap, 3000))  # After the count of soap, so it does not matter.
    found = shop.ok("GET", path)
    lines = {row["name"]: (row["counted"], row["expected"], row["value"]) for row in found["lines"]}
    assert lines == {"Soap": (8000, 10000, -1000), "Rice": (12000, 10000, 1000)}
    assert [row["name"] for row in found["missed"]] == ["Salt"]
    shop.ok("POST", f"{path}/finish", json={"missed_are_gone": True})
    assert shop.stock() == {"Soap": 5000, "Rice": 12000, "Salt": 0}
    after = {row["name"]: (row["counted"], row["expected"]) for row in shop.ok("GET", path)["lines"]}
    assert after == {"Soap": (8000, 10000), "Rice": (12000, 10000)}
    assert shop.owner.post(f"{path}/finish", json={}).status_code == 409
    assert shop.owner.post(f"{path}/entries", json=[]).status_code == 409
    assert shop.ok("GET", "/api/counts")[0]["state"] == "finished"
