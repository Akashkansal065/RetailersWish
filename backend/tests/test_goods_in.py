"""Freight in the cost, goods before their bill, kits, recipes, requests between stores, and ordering in time."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from test_insights import buy, period
from test_orders import order

from app.core import today


@pytest.fixture
def two(shop):
    shop.ok("POST", "/api/stores", json={"name": "Second"})
    return shop


def costs(shop):
    return {i["name"]: i.get("avg_cost") for i in shop.ok("GET", "/api/items")}


def purchase(shop, supplier, lines, total, **more):
    body = {"id": str(uuid4()), "supplier_id": supplier, "supplier_ref": uuid4().hex[:8], "supplier_date": str(today()),
            "lines": lines, "total": total, **more}
    shop.ok("POST", "/api/purchases", json=body)
    return body["id"]


def line(item, qty, price, **more):
    return {"item_id": item["id"], "qty": qty, "price": price, "gst_bp": 0, **more}


def books_balance(shop):
    """Every voucher adds up to nothing, and the balance sheet does too."""
    accounts = shop.ok("GET", "/api/accounts")["accounts"]
    assert sum(one["balance"] for one in accounts) == 0
    found = shop.ok("GET", f"/api/reports/books?{period()}")
    sheet = found["balance_sheet"]
    assert sum(one["amount"] for one in sheet["assets"]) == sum(one["amount"] for one in sheet["liabilities"])
    return {one["code"]: one["balance"] for one in accounts}, found["profit_and_loss"]


@pytest.mark.parametrize("by,expect", [("value", (11000, 22000)), ("qty", (11500, 21500)), (None, (10000, 20000))])
def test_freight_on_the_bill_is_part_of_the_cost(shop, by, expect):
    soap, oil = shop.item("Soap", 20000), shop.item("Oil", 40000)
    freight = shop.item("Freight", 0, is_service=True)
    purchase(shop, shop.party("supplier", "Mehta"), [
        line(soap, 10000, 10000), line(oil, 10000, 20000), line(freight, 1000, 30000)], 330000, spread=by)
    found = costs(shop)
    assert (found["Soap"], found["Oil"]) == expect
    _, result = books_balance(shop)
    assert result["net_profit"] == (0 if by else -30000)


def test_freight_that_comes_later(shop):
    soap = shop.item("Soap", 20000)
    bill = purchase(shop, shop.party("supplier", "Mehta"), [line(soap, 10000, 10000)], 100000)
    shop.sell((soap, 4000))
    body = {"id": str(uuid4()), "name": "Transport", "amount": 10000}
    for _ in range(2):  # A second click changes nothing.
        shop.ok("POST", f"/api/purchases/{bill}/charges", json=body)
    assert costs(shop)["Soap"] == 11000
    shop.ok("POST", "/api/expenses", json={"id": str(uuid4()), "method": "cash", "amount": 10000, "category": "Transport"})
    _, result = books_balance(shop)
    # 4 sold at 200 and bought at 100. Their part of the freight, 40, is a cost of this period.
    assert result["net_profit"] == 80000 - 40000 - 4000
    assert shop.ok("GET", f"/api/purchases/{bill}")["charges"][0]["name"] == "Transport"
    assert shop.owner.post(f"/api/purchases/{uuid4()}/charges", json={**body, "id": str(uuid4())}).status_code == 404


def test_goods_before_their_bill(shop):
    soap, supplier = shop.item("Soap", 20000, cost=9000), shop.party("supplier", "Mehta")
    po = order(shop, supplier, (soap, 10000))["id"]
    receipt = {"id": str(uuid4()), "supplier_id": supplier, "challan": "C-7", "order_id": po, "lines": [{"item_id": soap["id"], "qty": 10000}]}
    number = shop.ok("POST", "/api/receipts", json=receipt)["number"]
    assert shop.ok("POST", "/api/receipts", json=receipt)["number"] == number
    assert shop.stock()["Soap"] == 10000
    assert shop.ok("GET", f"/api/orders/{po}")["state"] == "received"
    accounts, result = books_balance(shop)
    assert (accounts["unbilled"], result["net_profit"]) == (-90000, 0)
    shop.sell((soap, 3000))
    # The bill has another price, and one piece fewer.
    bill = purchase(shop, supplier, [line(soap, 9000, 10000)], 90000, receipt_ids=[receipt["id"]])
    assert shop.stock()["Soap"] == 6000
    assert shop.ok("GET", f"/api/orders/{po}")["state"] == "partly"
    accounts, _ = books_balance(shop)
    assert accounts["unbilled"] == 0
    assert shop.ok("GET", f"/api/purchases/{bill}")["receipts"] == [number]
    assert shop.ok("GET", f"/api/receipts/{receipt['id']}")["state"] == "billed"
    assert shop.owner.post(f"/api/receipts/{receipt['id']}/send-back").status_code == 409


def test_goods_that_go_back_without_a_bill(shop):
    syrup = shop.item("Syrup", 10000, cost=5000, tracks_batches=True)
    supplier, other = shop.party("supplier", "Mehta"), shop.party("supplier", "Gupta")
    receipt = {"id": str(uuid4()), "supplier_id": supplier, "lines": [
        {"item_id": syrup["id"], "qty": 5000, "batch": {"number": "B1"}}, {"item_id": syrup["id"], "qty": 2000}]}
    shop.ok("POST", "/api/receipts", json=receipt)
    wrong = {"id": str(uuid4()), "supplier_id": other, "supplier_ref": "1", "supplier_date": str(today()),
             "lines": [line(syrup, 1000, 1)], "total": 1, "receipt_ids": [receipt["id"]]}
    assert shop.owner.post("/api/purchases", json=wrong).status_code == 422
    assert shop.ok("GET", "/api/batches")[0]["qty"] == 5000
    shop.ok("POST", f"/api/receipts/{receipt['id']}/send-back")
    assert shop.stock()["Syrup"] == 0 and shop.ok("GET", "/api/batches") == []
    assert books_balance(shop)[0]["unbilled"] == 0


def test_a_kit_takes_its_parts(shop):
    supplier = shop.party("supplier", "Mehta")
    tea, cup, hamper = shop.item("Tea", 10000), shop.item("Cup", 5000), shop.item("Hamper", 30000)
    buy(shop, tea, supplier, 6000)
    buy(shop, cup, supplier, 2000)
    kit = {"id": str(uuid4()), "kind": "kit", "lines": [{"item_id": tea["id"], "qty": 1000}, {"item_id": cup["id"], "qty": 2000}]}
    shop.ok("PUT", f"/api/items/{hamper['id']}/recipe", json=kit)
    assert next(i for i in shop.ok("GET", "/api/items") if i["name"] == "Hamper")["stock"] == 5000
    bill = shop.sell((hamper, 2000))
    assert shop.stock() == {"Tea": 8000, "Cup": 6000}
    profit = shop.ok("GET", f"/api/reports/profit?{period()}&by=item")
    assert (profit[0]["sales"], profit[0]["cost"]) == (60000, 20000)
    # The kit changes, but the return still brings back what was sold.
    shop.ok("PUT", f"/api/items/{hamper['id']}/recipe", json={**kit, "lines": [{"item_id": tea["id"], "qty": 5000}]})
    shop.ok("POST", "/api/returns", json={"id": str(uuid4()), "bill_id": bill["id"], "lines": [{"line": 1, "qty": 1000}],
                                          "refunds": [{"method": "cash", "amount": 30000}]})
    assert shop.stock() == {"Tea": 9000, "Cup": 8000}
    books_balance(shop)
    nested = {"id": str(uuid4()), "kind": "kit", "lines": [{"item_id": hamper["id"], "qty": 1000}]}
    assert shop.owner.put(f"/api/items/{cup['id']}/recipe", json=nested).status_code == 422
    itself = {**kit, "lines": [{"item_id": tea["id"], "qty": 1000}]}
    assert shop.owner.put(f"/api/items/{tea['id']}/recipe", json=itself).status_code == 422
    assert shop.owner.put(f"/api/items/{cup['id']}/recipe", json=itself).status_code == 409  # It has stock.


def test_an_order_for_a_kit_holds_its_parts(shop):
    tea, hamper, meena = shop.item("Tea", 10000), shop.item("Hamper", 30000), shop.party("customer", "Meena")
    buy(shop, tea, shop.party("supplier", "Mehta"), 6000, 4000)
    shop.ok("PUT", f"/api/items/{hamper['id']}/recipe", json={"id": str(uuid4()), "kind": "kit", "lines": [{"item_id": tea["id"], "qty": 2000}]})
    shop.ok("POST", "/api/sale-orders", json={"id": str(uuid4()), "kind": "order", "party_id": meena, "hold": True,
                                              "lines": [{"item_id": hamper["id"], "qty": 1000, "price": 30000}]})
    assert shop.ok("GET", "/api/stock")[0]["held"] == 2000
    bill = shop.sell((hamper, 2000))
    assert "Sold goods that are held for an order" in shop.ok("GET", f"/api/bills/{bill['id']}")["flags"]


def test_making_sweets(shop):
    supplier = shop.party("supplier", "Mehta")
    milk, sugar, barfi = shop.item("Milk", 6000), shop.item("Sugar", 5000), shop.item("Barfi", 60000)
    buy(shop, milk, supplier, 5000)
    buy(shop, sugar, supplier, 4000)
    parts = [{"item_id": milk["id"], "qty": 4000}, {"item_id": sugar["id"], "qty": 1000}]
    shop.ok("PUT", f"/api/items/{barfi['id']}/recipe", json={"id": str(uuid4()), "kind": "made", "makes": 2000, "lines": parts})
    body = {"id": str(uuid4()), "item_id": barfi["id"], "qty": 2000, "lines": parts}
    for _ in range(2):
        shop.ok("POST", "/api/productions", json=body)
    assert shop.stock() == {"Milk": 6000, "Sugar": 9000, "Barfi": 2000}
    assert costs(shop)["Barfi"] == 12000
    assert books_balance(shop)[1]["net_profit"] == 0
    too_much = {**body, "id": str(uuid4()), "lines": [{"item_id": milk["id"], "qty": 7000}]}
    assert shop.owner.post("/api/productions", json=too_much).status_code == 409
    assert shop.ok("GET", "/api/productions")[0]["lines"][0]["name"] == "Milk"


def test_a_store_asks_another(two):
    shop, soap = two, two.item("Soap", 5000)
    first, second = ({"X-Store": one["id"]} for one in sorted(shop.ok("GET", "/api/stores"), key=lambda s: s["name"] == "Second"))
    shop.ok("POST", "/api/stock/corrections", headers=first, json={"id": str(uuid4()), "item_id": soap["id"], "counted": 10000, "reason": "Start"})
    asked = {"id": str(uuid4()), "from_store": first["X-Store"], "lines": [{"item_id": soap["id"], "qty": 5000}]}
    shop.ok("POST", "/api/stock-requests", headers=second, json=asked)
    path = f"/api/stock-requests/{asked['id']}"

    def send(qty, **more):
        body = {"id": str(uuid4()), "to_store": second["X-Store"], "lines": [{"item_id": soap["id"], "qty": qty}], "request_id": asked["id"], **more}
        return shop.owner.post("/api/transfers", headers=first, json=body)

    sent = send(2000).json()["id"]
    assert shop.ok("GET", path, headers=first)["state"] == "partly"
    shop.ok("POST", f"/api/transfers/{sent}/cancel", headers=first)
    assert shop.ok("GET", path)["state"] == "open"
    assert send(5000).status_code == 201
    assert shop.ok("GET", path)["state"] == "sent"
    assert send(1000, request_id=str(uuid4())).status_code == 404
    assert shop.owner.post("/api/stock-requests", headers=first, json={**asked, "id": str(uuid4())}).status_code == 422


def test_ordering_before_it_is_too_late(shop):
    slow = shop.item("Imported soap", 5000, lead_days=30, order_min=100000)
    buy(shop, slow, shop.party("supplier", "Mehta"), 1000, 40000)
    assert shop.ok("GET", "/api/orders/suggestions") == []
    shop.sell((slow, 20000))  # 20 are left, and 20 sell in the 30 days that a delivery takes.
    shop.sell((slow, 1000))
    row = shop.ok("GET", "/api/orders/suggestions?days=30")[0]
    assert (row["lead_days"], row["suggested"]) == (30, 100000)
    shop.ok("PATCH", f"/api/items/{slow['id']}", json={"lead_days": None, "order_min": 0})
    assert shop.ok("GET", "/api/orders/suggestions") == []


def test_goods_held_for_an_order(shop):
    soap, meena = shop.item("Soap", 5000), shop.party("customer", "Meena")
    buy(shop, soap, shop.party("supplier", "Mehta"), 1000, 5000)
    body = {"id": str(uuid4()), "kind": "order", "party_id": meena, "hold": True, "lines": [{"item_id": soap["id"], "qty": 4000, "price": 5000}]}
    shop.ok("POST", "/api/sale-orders", json=body)
    assert shop.ok("GET", "/api/stock")[0]["held"] == 4000
    flags = lambda bill: shop.ok("GET", f"/api/bills/{bill['id']}")["flags"]
    assert flags(shop.sell((soap, 1000))) == []
    assert flags(shop.sell((soap, 1000))) == ["Sold goods that are held for an order"]
    assert shop.ok("GET", "/api/orders/suggestions")[0]["held"] == 4000
    assert flags(shop.sell((soap, 3000), party=meena, order_id=body["id"])) == []
    assert shop.ok("GET", "/api/stock")[0]["held"] == 1000
    shop.ok("POST", f"/api/sale-orders/{body['id']}/close", json={})
    assert shop.ok("GET", "/api/stock")[0]["held"] == 0


def test_more_barcodes(shop, other_shop):
    soap, oil = shop.item("Soap", 5000, barcode="111"), shop.item("Oil", 5000)
    path = f"/api/items/{soap['id']}/barcodes"
    shop.ok("PUT", path, json={"codes": [{"code": "CASE-1", "qty": 12000}, {"code": "112"}]})
    found = next(i for i in shop.ok("GET", "/api/items") if i["name"] == "Soap")
    assert found["barcodes"] == [{"code": "112", "qty": 1000}, {"code": "CASE-1", "qty": 12000}]
    assert shop.owner.put(f"/api/items/{oil['id']}/barcodes", json={"codes": [{"code": "111"}]}).status_code == 409
    assert shop.owner.put(f"/api/items/{oil['id']}/barcodes", json={"codes": [{"code": "112"}]}).status_code == 409
    assert shop.owner.patch(f"/api/items/{oil['id']}", json={"barcode": "112"}).status_code == 409
    shop.ok("PUT", path, json={"codes": []})
    shop.ok("PATCH", f"/api/items/{oil['id']}", json={"barcode": "112"})
    assert other_shop.owner.put(path, json={"codes": []}).status_code == 404


def test_who_bought_a_batch(shop):
    syrup, meena = shop.item("Syrup", 10000, tracks_batches=True), shop.party("customer", "Meena", phone="9811022222")
    buy(shop, syrup, shop.party("supplier", "Mehta"), 5000, batch={"number": "B1", "expires": str(today() + timedelta(days=90))})
    batch = shop.ok("GET", "/api/batches")[0]["id"]
    kept, back = shop.sell((syrup, 2000), party=meena), shop.sell((syrup, 1000))
    shop.ok("POST", "/api/returns", json={"id": str(uuid4()), "bill_id": back["id"], "lines": [{"line": 1, "qty": 1000}],
                                          "refunds": [{"method": "cash", "amount": 10000}]})
    rows = shop.ok("GET", f"/api/batches/{batch}/sales")
    assert [(r["number"], r["phone"], r["qty"]) for r in rows] == [(kept["number"], "9811022222", 2000)]


def test_a_coupon(shop):
    soap, day = shop.item("Soap", 10000), str(today())
    offer = {"id": str(uuid4()), "name": "Diwali", "kind": "bill_percent", "value": 1000, "starts": day, "code": "diwali10", "max_uses": 1}
    shop.ok("POST", "/api/offers", json=offer)
    assert shop.owner.post("/api/offers", json={**offer, "id": str(uuid4())}).status_code == 409
    used = [{"id": offer["id"], "amount": 1000}]
    flags = lambda **more: shop.ok("GET", f"/api/bills/{shop.sell((soap, 1000, 1000), offers=used, **more)['id']}")["flags"]
    assert flags(coupon="DIWALI10") == []
    assert flags(coupon="DIWALI10") == ["The coupon was used too often"]
    assert flags() == ["Offers differ from the current ones"]


def test_the_shift_of_a_cashier(shop):
    shop.add("ravi")
    ravi, soap = shop.sign_in("ravi"), shop.item("Soap", 10000)
    now = f"start={today()}&end={today()}"
    shift = {"id": str(uuid4()), "opening": 50000}
    shop.ok("POST", "/api/shifts", ravi, json=shift)
    assert ravi.post("/api/shifts", json={"id": str(uuid4()), "opening": 0}).status_code == 409
    shop.sell((soap, 2000), who=ravi, paid=[("cash", 15000), ("upi", 5000)])
    shop.sell((soap, 1000))  # by somebody else
    row = shop.ok("GET", f"/api/shifts?{now}", ravi)[0]
    assert "expected" not in row
    row = shop.ok("GET", f"/api/shifts?{now}")[0]
    assert (row["expected"], row["bills"]) == ({"cash": 65000, "upi": 5000, "card": 0}, 1)
    shop.ok("POST", f"/api/shifts/{shift['id']}/end", ravi, json={"cash": 64000, "upi": 5000})
    assert ravi.post(f"/api/shifts/{shift['id']}/end", json={"cash": 65000}).status_code == 409
    # A bill that was made in the shift and arrives now still counts.
    row = shop.ok("GET", f"/api/shifts?{now}")[0]
    assert row["expected"]["cash"] - row["cash"] == 1000
    late = shop.bill((soap, 1000), who=ravi, at=datetime.fromisoformat(row["at"]).astimezone(UTC) + timedelta(milliseconds=1))
    assert shop.send(late, who=ravi) == ["saved"]
    assert shop.ok("GET", f"/api/shifts?{now}")[0]["expected"]["cash"] == 75000


def test_what_each_store_earned(two):
    shop, soap = two, two.item("Soap", 10000, cost=6000)
    first, second = ({"X-Store": one["id"]} for one in sorted(shop.ok("GET", "/api/stores"), key=lambda s: s["name"] == "Second"))
    counter = shop.ok("POST", "/api/counters", headers=second, json={"name": "B", "device_id": str(uuid4())})["code"]
    shop.counter, shop.seq = counter, 0
    shop.sell((soap, 5000))
    shop.ok("POST", "/api/expenses", headers=second, json={"id": str(uuid4()), "method": "cash", "amount": 5000, "category": "Rent"})
    shop.ok("POST", "/api/expenses", headers=first, json={"id": str(uuid4()), "method": "cash", "amount": 3000, "category": "Tea"})
    shop.ok("POST", "/api/journals", json={"id": str(uuid4()), "day": str(today()), "lines": [
        {"account": "bank_charges", "amount": 100}, {"account": "capital", "amount": -100}]})
    found = {one["name"]: one["profit"] for one in shop.ok("GET", f"/api/reports/stores?{period()}")}
    assert sorted(found.values()) == [-3000, -100, 20000 - 5000]
    assert found["Second"] == 15000 and found[""] == -100
