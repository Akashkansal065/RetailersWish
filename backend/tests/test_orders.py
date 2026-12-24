"""Purchase orders, matching them with supplier bills, and what to order."""

from uuid import uuid4

YEAR = "start=2026-04-01&end=2027-03-31"


def order(shop, supplier, *lines, order_id=None):
    body = {"id": order_id or str(uuid4()), "supplier_id": supplier, "lines": [
        {"item_id": item["id"], "qty": qty, "price": 5000} for item, qty in lines]}
    return shop.ok("POST", "/api/orders", json=body)


def buy(shop, supplier, item, qty, order_id=None, ref=None, who=None):
    total = 5000 * qty // 1000
    return (who or shop.owner).post("/api/purchases", json={
        "id": str(uuid4()), "supplier_id": supplier, "supplier_ref": ref or uuid4().hex,
        "supplier_date": "2026-12-01", "total": total, "order_id": order_id,
        "lines": [{"item_id": item["id"], "qty": qty, "price": 5000, "gst_bp": 0}]})


def test_order_is_matched_with_the_goods_that_arrive(shop):
    soap, hul = shop.item("Soap"), shop.party("supplier", "HUL")
    made = order(shop, hul, (soap, 10000))
    assert made["number"].startswith("PO/")
    assert order(shop, hul, (soap, 10000), order_id=made["id"]) == made
    assert shop.stock()["Soap"] == 0
    path = f"/api/orders/{made['id']}"
    def state():
        found = shop.ok("GET", path)
        return found["state"], found["lines"][0]["received"]
    assert state() == ("open", 0)
    bought = buy(shop, hul, soap, 4000, made["id"]).json()
    assert state() == ("partly", 4000)
    shop.ok("POST", "/api/purchase-returns", json={
        "id": str(uuid4()), "purchase_id": bought["id"], "lines": [{"line": 1, "qty": 1000}]})
    assert state() == ("partly", 3000)
    buy(shop, hul, soap, 7000, made["id"])
    assert state() == ("received", 10000)
    listed = shop.ok("GET", f"/api/orders?{YEAR}")
    assert [(o["number"], o["total"]) for o in listed] == [(made["number"], 50000)]
    assert len(shop.ok("GET", path)["purchases"]) == 2


def test_closing_an_order_stops_waiting(shop):
    soap, hul = shop.item("Soap", low_stock=5000), shop.party("supplier", "HUL")
    made = order(shop, hul, (soap, 20000))
    assert shop.ok("GET", "/api/orders/suggestions") == []  # enough is coming
    shop.ok("POST", f"/api/orders/{made['id']}/close")
    shop.ok("POST", f"/api/orders/{made['id']}/close")
    assert shop.ok("GET", f"/api/orders/{made['id']}")["state"] == "closed"
    assert len(shop.ok("GET", "/api/orders/suggestions")) == 1


def test_suggestions(shop):
    slow = shop.item("Candle", low_stock=5000, opening=5000)
    fast = shop.item("Milk", opening=32000)
    shop.item("Broom", opening=50000)
    hul = shop.party("supplier", "HUL")
    buy(shop, hul, slow, 1000)
    shop.sell((slow, 1000), (fast, 30000))
    found = {row["name"]: row for row in shop.ok("GET", "/api/orders/suggestions?days=15")}
    assert set(found) == {"Candle", "Milk"}
    assert (found["Candle"]["suggested"], found["Candle"]["supplier"]) == (5000, "HUL")
    # 30 sold in 30 days: 15 days need 15, and 2 are left.
    assert (found["Milk"]["suggested"], found["Milk"]["supplier"]) == (13000, None)


def test_an_order_belongs_to_its_supplier_and_shop(shop, other_shop):
    soap, hul, itc = shop.item("Soap"), shop.party("supplier", "HUL"), shop.party("supplier", "ITC")
    made = order(shop, hul, (soap, 10000))
    assert buy(shop, itc, soap, 1000, made["id"]).status_code == 404
    assert other_shop.owner.get(f"/api/orders/{made['id']}").status_code == 404
    assert other_shop.owner.post(f"/api/orders/{made['id']}/close").status_code == 404
    twice = {"id": str(uuid4()), "supplier_id": hul,
             "lines": [{"item_id": soap["id"], "qty": 1000}] * 2}
    assert shop.owner.post("/api/orders", json=twice).status_code == 422
