"""Distributors: free goods, price lists, credit days, beats, field orders and trips."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest

from app.core import today
from app.offers import free_for, price_for

DAY = str(today())
CASES = json.loads((Path(__file__).parents[2] / "shared" / "price_cases.json").read_text())


@pytest.mark.parametrize("case", CASES)
def test_shared_price_cases(case):
    price = price_for(case["item"], case["qty"], case["usual"], case["wholesale"], case["price_list"])
    assert [*price, free_for(case["item"], case["qty"])] == case["expected"]


def flags(shop, bill):
    return shop.ok("GET", f"/api/bills/{bill['id']}")["flags"]


def limited(shop, *permissions):
    shop.new_role("Limited", *permissions)
    shop.add("lim", "Limited")
    return shop.sign_in("lim")


# ---- Free goods ----


def test_free_goods_lower_the_cost_and_come_back_with_the_rest(shop):
    soap = shop.item("Soap", 2000, scheme_buy=10, scheme_free=1)
    supplier = shop.party("supplier", "Company")
    bought = {"id": str(uuid4()), "supplier_id": supplier, "supplier_ref": "1", "supplier_date": DAY,
              "lines": [{"item_id": soap["id"], "qty": 100_000, "free": 10_000, "price": 1100, "gst_bp": 0}],
              "total": 110_000}
    shop.ok("POST", "/api/purchases", json=bought)
    assert shop.stock()["Soap"] == 110_000
    assert shop.ok("GET", "/api/items")[0]["cost"] == 1000

    bill = shop.bill((soap, 20_000))
    bill["lines"][0]["free"] = 2000
    assert shop.send(bill) == ["saved"] and flags(shop, bill) == []
    assert shop.stock()["Soap"] == 88_000
    profit = shop.ok("GET", f"/api/reports/profit?start={DAY}&end={DAY}&by=item")[0]
    assert (profit["sales"], profit["cost"]) == (40_000, 22_000)

    def back(qty, amount):
        shop.ok("POST", "/api/returns", json={
            "id": str(uuid4()), "bill_id": bill["id"], "lines": [{"line": 1, "qty": qty}],
            "refunds": [{"method": "cash", "amount": amount}]})
        return shop.stock()["Soap"]

    assert back(5000, 10_000) == 93_000  # Not enough for a whole free piece.
    assert back(10_000, 20_000) == 104_000
    assert back(5000, 10_000) == 110_000  # Everything is back.
    books = shop.ok("GET", f"/api/reports/profit?start={DAY}&end={DAY}&by=item")[0]
    assert (books["sales"], books["cost"]) == (0, 0)


def test_too_many_free_goods_are_flagged(shop):
    soap = shop.item("Soap", 2000, scheme_buy=10, scheme_free=1)
    cashier = limited(shop, "billing.counter.edit")
    bill = shop.bill((soap, 10_000), who=cashier)
    bill["lines"][0]["free"] = 2000
    assert shop.send(bill, who=cashier) == ["saved"]
    assert flags(shop, bill) == ["More free goods than the scheme gives"]


# ---- Prices and credit ----


def test_price_lists(shop):
    soap, oil = shop.item("Soap", 10_000), shop.item("Oil", 20_000)
    gold = str(uuid4())
    shop.ok("POST", "/api/price-lists", json={"id": gold, "name": "Gold", "less_bp": 1000})
    shop.ok("POST", f"/api/price-lists/{gold}/items/{oil['id']}", json={"price": 15_000})
    customer = shop.party("customer", "Mohan", price_list_id=gold)
    good = shop.sell(({**soap, "price": 9000}, 1000), ({**oil, "price": 15_000}, 1000), party=customer)
    assert flags(shop, good) == []
    assert flags(shop, shop.sell((soap, 1000), party=customer)) == ["Price differs from the item list"]
    shop.ok("POST", f"/api/price-lists/{gold}/items/{oil['id']}", json={"price": None})
    assert shop.ok("GET", "/api/price-lists")[0]["items"] == {}
    assert shop.owner.post("/api/price-lists", json={"id": str(uuid4()), "name": "gold"}).status_code == 409
    person = limited(shop, "customers.list.edit")
    reply = person.patch(f"/api/customers/{customer}", json={"price_list_id": None})
    assert reply.status_code == 403


def test_due_days_and_dues_by_age(shop, admin):
    soap = shop.item("Soap", 10_000)
    customer = shop.party("customer", "Mohan", credit_days=10)
    old = shop.sell((soap, 3000), party=customer, paid=[], at=datetime.now(UTC) - timedelta(days=40))
    assert shop.ok("GET", f"/api/bills/{old['id']}")["due"] == str(today() - timedelta(days=30))
    shop.sell((soap, 1000), party=customer, paid=[])

    def dues():
        row = shop.ok("GET", "/api/reports/dues")[0]
        return row["balance"], row["overdue"], row["over_30"], row["over_60"]

    assert dues() == (40_000, 30_000, 30_000, 0)
    cashier = limited(shop, "billing.counter.edit")
    late = shop.bill((soap, 1000), who=cashier, party=customer, paid=[])
    assert shop.send(late, who=cashier) == ["saved"]
    assert flags(shop, late) == ["The customer had overdue bills"]
    payment = str(uuid4())
    shop.ok("POST", f"/api/customers/{customer}/payments",
            json={"id": payment, "amount": 25_000, "method": "bank"})
    assert dues() == (25_000, 5000, 5000, 0)  # The oldest is paid first.
    shop.ok("POST", f"/api/customers/{customer}/payments/{payment}/cancel")
    assert dues() == (50_000, 30_000, 30_000, 0)  # A bounced cheque leaves the old dues old.


# ---- Beats ----


def beat_shop(shop):
    """Two beats. Sunil signs in and walks the first one."""
    shop.ok("PATCH", "/api/business", json={"distributor": True})
    user = shop.add("sunil", "Field salesperson")
    sunil = str(uuid4())
    shop.ok("POST", "/api/salespeople", json={"id": sunil, "name": "Sunil", "user_id": user})
    north, south = str(uuid4()), str(uuid4())
    shop.ok("POST", "/api/beats", json={"id": north, "name": "North", "days": [3, 1, 3], "salesperson_id": sunil})
    shop.ok("POST", "/api/beats", json={"id": south, "name": "South"})
    mine = shop.party("customer", "Mohan", beat_id=north, wholesale=True, address="Main Road")
    other = shop.party("customer", "Zed", beat_id=south)
    return shop.sign_in("sunil"), mine, other


def test_a_salesperson_sees_only_their_beats(shop):
    sunil, _, other = beat_shop(shop)
    data = shop.ok("GET", "/api/field", sunil)
    assert [(b["name"], b["days"]) for b in data["beats"]] == [("North", [1, 3])]
    assert [c["name"] for c in data["customers"]] == ["Mohan"]
    assert {c["name"] for c in shop.ok("GET", "/api/field")["customers"]} == {"Mohan", "Zed"}
    assert sunil.get(f"/api/field/customers/{other}").status_code == 404
    visit = {"id": str(uuid4()), "party_id": other, "result": "closed"}
    assert sunil.post("/api/field/visits", json=visit).status_code == 404
    for path in ("/api/customers", "/api/bills", f"/api/visits?start={DAY}&end={DAY}"):
        assert sunil.get(path).status_code == 403
    shop.add("new", "Field salesperson")
    assert "not linked" in shop.sign_in("new").get("/api/field").json()["detail"]


def test_field_order_uses_the_shops_prices(shop):
    sunil, mine, _ = beat_shop(shop)
    soap = shop.item("Soap", 2000, wholesale_price=1800, scheme_buy=10, scheme_free=1)
    body = {"id": str(uuid4()), "party_id": mine, "lines": [{"item_id": soap["id"], "qty": 25_000}]}
    first = shop.ok("POST", "/api/field/orders", sunil, json=body)
    assert shop.ok("POST", "/api/field/orders", sunil, json=body) == first
    order = shop.ok("GET", f"/api/sale-orders/{first['id']}")
    line = order["lines"][0]
    assert (line["price"], line["free"], order["total"], order["beat"]) == (1800, 2000, 45_000, "North")
    shop.ok("POST", "/api/field/visits", sunil, json={"id": str(uuid4()), "party_id": mine, "result": "no_order"})
    seen = shop.ok("GET", f"/api/visits?start={DAY}&end={DAY}")
    assert [(v["result"], v["total"], v["salesperson"]) for v in seen] == [
        ("no_order", 0, "Sunil"), ("order", 45_000, "Sunil")]


def test_collected_money_counts_when_the_office_has_it(shop):
    sunil, mine, _ = beat_shop(shop)
    soap = shop.item("Soap", 10_000)
    shop.sell((soap, 1000), party=mine, paid=[])
    bad = {"id": str(uuid4()), "party_id": mine, "method": "cheque", "amount": 5000}
    assert sunil.post("/api/field/collections", json=bad).status_code == 422
    cheque = {**bad, "reference": "000123", "cheque_date": DAY}
    cash = {"id": str(uuid4()), "party_id": mine, "method": "cash", "amount": 2000}
    lost = {"id": str(uuid4()), "party_id": mine, "method": "cash", "amount": 900}
    for one in (cheque, cash, cash, lost):
        shop.ok("POST", "/api/field/collections", sunil, json=one)
    assert shop.balance("customer", mine) == 10_000
    assert shop.ok("GET", "/api/field", sunil)["customers"][0]["collected"] == 7900
    for one, kind in ((cheque, "received"), (cheque, "received"), (cash, "received"), (lost, "declined")):
        shop.ok("POST", f"/api/collections/{one['id']}/end", json={"kind": kind})
    again = shop.owner.post(f"/api/collections/{lost['id']}/end", json={"kind": "received"})
    assert again.status_code == 409
    assert shop.balance("customer", mine) == 3000
    entry = shop.ok("GET", f"/api/customers/{mine}")["entries"]
    assert {(e["method"], e["note"]) for e in entry if e["kind"] == "payment"} == {
        ("bank", "Collected by Sunil, cheque 000123"), ("cash", "Collected by Sunil")}
    assert sunil.post(f"/api/collections/{cash['id']}/end", json={"kind": "received"}).status_code == 403


# ---- Trips ----


def test_a_trip_out_and_back(shop):
    _, mine, _ = beat_shop(shop)
    soap = shop.item("Soap", 10_000)
    one, two = (shop.sell((soap, 2000), party=mine, paid=[]) for _ in range(2))
    shop.sell((soap, 1000))  # Taken home by a walk-in customer.
    assert {row["id"] for row in shop.ok("GET", "/api/trips/ready")} == {one["id"], two["id"]}
    trip = {"id": str(uuid4()), "driver": "Raju", "vehicle": "mh12ab1234", "bills": [one["id"], two["id"]]}
    shop.ok("POST", "/api/trips", json=trip)
    shop.ok("POST", "/api/trips", json=trip)
    twice = shop.owner.post("/api/trips", json={**trip, "id": str(uuid4())})
    assert twice.status_code == 409
    path = f"/api/trips/{trip['id']}"
    sheet = shop.ok("GET", path)
    assert [(g["name"], g["qty"]) for g in sheet["goods"]] == [("Soap", 4000)]
    assert [b["to_collect"] for b in sheet["bills"]] == [20_000, 20_000]
    assert sheet["bills"][0]["address"] == "Main Road"
    shop.ok("POST", f"{path}/bills/{one['id']}", json={
        "kind": "delivered", "collected": {"method": "cash", "amount": 15_000}})
    shop.ok("POST", f"{path}/bills/{two['id']}", json={"kind": "came_back", "note": "Closed"})
    assert shop.balance("customer", mine) == 25_000
    listed = shop.ok("GET", f"/api/trips?start={DAY}&end={DAY}")[0]
    assert (listed["bills"], listed["on_the_way"], listed["vehicle"]) == (2, 0, "MH12AB1234")
    assert [row["id"] for row in shop.ok("GET", "/api/trips/ready")] == [two["id"]]


def test_shops_do_not_see_each_others_distribution(shop, other_shop):
    beat_shop(shop)
    assert other_shop.ok("GET", "/api/beats") == []
    beat = shop.ok("GET", "/api/beats")[0]["id"]
    assert other_shop.owner.post("/api/customers", json={
        "id": str(uuid4()), "name": "X", "beat_id": beat}).status_code == 404


def test_sales_by_customer_and_beat(shop):
    _, mine, _ = beat_shop(shop)
    soap = shop.item("Soap", 10_000)
    shop.sell((soap, 1000), party=mine)
    shop.sell((soap, 2000))
    for by, name in (("customer", "Mohan"), ("beat", "North")):
        rows = shop.ok("GET", f"/api/reports/sales?start={DAY}&end={DAY}&by={by}")
        assert {row["label"]: row["total"] for row in rows} == {"": 20_000, name: 10_000}


def test_turning_distribution_on_again_does_not_bring_the_role_back(shop):
    shop.ok("PATCH", "/api/business", json={"distributor": True})
    shop.ok("DELETE", f"/api/roles/{shop.role('Field salesperson')}")
    shop.ok("PATCH", "/api/business", json={"distributor": True})
    assert "Field salesperson" not in {r["name"] for r in shop.ok("GET", "/api/roles")}
