"""Quotations, customer orders with an advance, home delivery and salespeople."""

from datetime import timedelta
from uuid import uuid4

from app.core import today


def order(shop, item, qty=2000, expect=201, **more):
    body = {"id": str(uuid4()), "kind": "order",
            "lines": [{"item_id": item["id"], "qty": qty, "price": item["price"]}], **more}
    for _ in range(2):
        reply = shop.owner.post("/api/sale-orders", json=body)
        assert reply.status_code == expect, reply.text
    return body["id"]


def look(shop, order_id):
    return shop.ok("GET", f"/api/sale-orders/{order_id}")


def test_an_order_with_advance_becomes_a_bill(shop):
    cake = shop.item("Cake", 50000, opening=5000)
    meena = shop.party("customer", "Meena")
    agreed = {**cake, "price": 45000}
    made = order(shop, agreed, party_id=meena, due=str(today() + timedelta(days=3)),
                 advance=[{"method": "cash", "amount": 20000}, {"method": "upi", "amount": 10000}])
    assert shop.balance("customer", meena) == -30000 and shop.stock() == {"Cake": 5000}
    assert look(shop, made)["state"] == "open"
    bill = shop.sell((agreed, 2000), party=meena, order_id=made, advance=30000,
                     paid=[("cash", 60000)])
    assert shop.balance("customer", meena) == 0
    saved = shop.ok("GET", f"/api/bills/{bill['id']}")
    assert saved["flags"] == [] and saved["advance"] == 30000
    assert saved["order_number"].startswith("SO/")
    assert look(shop, made)["state"] == "billed"
    day = f"start={today()}&end={today()}"
    assert [row["state"] for row in shop.ok("GET", f"/api/sale-orders?{day}")] == ["billed"]
    much = shop.bill((agreed, 1000), party=meena, order_id=made, advance=1, paid=[("cash", 45000)])
    assert "advance is more" in shop.send(much)[0]


def test_a_cancelled_order_gives_the_advance_back(shop):
    cake = shop.item("Cake", 50000)
    meena = shop.party("customer", "Meena")
    paid = [{"method": "cash", "amount": 20000}, {"method": "upi", "amount": 10000}]
    made = order(shop, cake, party_id=meena, advance=paid)
    for _ in range(2):
        shop.ok("POST", f"/api/sale-orders/{made}/close", json={"refund": True})
    assert shop.balance("customer", meena) == 0
    assert look(shop, made)["state"] == "closed" and look(shop, made)["refunded"]
    day = f"start={today()}&end={today()}"
    assert sum(row["amount"] for row in shop.ok("GET", f"/api/daybook?{day}")["entries"]) == 0
    half = order(shop, cake, party_id=meena, advance=paid)
    shop.sell((cake, 1000), party=meena, order_id=half, advance=30000, paid=[("cash", 20000)])
    assert look(shop, half)["state"] == "partly"
    refused = shop.owner.post(f"/api/sale-orders/{half}/close", json={"refund": True})
    assert refused.status_code == 409


def test_a_quotation_needs_no_customer_and_takes_no_money(shop):
    cake = shop.item("Cake", 50000)
    quote = order(shop, cake, kind="quote", party_name="Walk-in")
    assert look(shop, quote)["number"].startswith("QT/")
    order(shop, cake, kind="quote", advance=[{"method": "cash", "amount": 1}], expect=422)
    order(shop, cake, expect=422)
    meena = shop.party("customer", "Meena")
    order(shop, cake, party_id=meena, advance=[{"method": "cash", "amount": 100001}], expect=422)


def test_home_delivery(shop):
    cake = shop.item("Cake", 50000)
    meena = shop.party("customer", "Meena")
    bill = shop.sell((cake, 1000), party=meena, paid=[("upi", 20000)],
                     delivery={"address": "12 MG Road", "phone": "98100 00000"})
    day = f"start={today()}&end={today()}"
    row = shop.ok("GET", f"/api/deliveries?{day}")[0]
    assert (row["state"], row["to_collect"]) == ("waiting", 30000)
    path = f"/api/deliveries/{bill['id']}/steps"
    shop.ok("POST", path, json={"kind": "sent", "person": "Raju"})
    shop.ok("POST", path, json={"kind": "came_back", "note": "Nobody home"})
    shop.ok("POST", path, json={"kind": "sent"})
    much = {"kind": "delivered", "collected": {"method": "cash", "amount": 30001}}
    assert shop.owner.post(path, json=much).status_code == 422
    for _ in range(2):  # A second click collects nothing more.
        shop.ok("POST", path, json={"kind": "delivered",
                                    "collected": {"method": "cash", "amount": 30000}})
    row = shop.ok("GET", f"/api/deliveries?{day}")[0]
    assert (row["state"], row["person"]) == ("delivered", "Raju")
    assert shop.balance("customer", meena) == 0
    assert shop.owner.post(path, json={"kind": "sent"}).status_code == 409


def test_commission_goes_down_with_returns(shop):
    shop.regular_gst()
    saree = shop.item("Saree", 105000, 500)
    lata = str(uuid4())
    body = {"id": lata, "name": "Lata", "commission_bp": 200}
    for _ in range(2):
        shop.ok("POST", "/api/salespeople", json=body)
    assert shop.owner.post(
        "/api/salespeople", json=body | {"id": str(uuid4()), "name": "lata"}).status_code == 409
    bill = shop.sell((saree, 3000), salesperson_id=lata)
    shop.sell((saree, 1000))
    shop.ok("POST", "/api/returns", json={
        "id": str(uuid4()), "bill_id": bill["id"], "lines": [{"line": 1, "qty": 1000}],
        "refunds": [{"method": "cash", "amount": 105000}]})
    rows = shop.ok("GET", f"/api/reports/salespeople?start={today()}&end={today()}")
    found = {row["name"]: (row["bills"], row["taxable"], row["commission"]) for row in rows}
    assert found == {"Lata": (1, 200000, 4000), None: (1, 100000, 0)}
    unknown = shop.bill((saree, 1000), salesperson_id=str(uuid4()))
    assert "salesperson is not" in shop.send(unknown)[0]


def test_a_service_has_no_stock(shop):
    charge = shop.item("Delivery charge", 5000, is_service=True)
    shop.sell((charge, 1000))
    assert shop.stock() == {}
