"""Stock, bills and money of each store, people limited to one, and transfers."""

import os
from uuid import uuid4

import psycopg
import pytest
from conftest import PASSWORD

TODAY = "start=2020-01-01&end=2021-01-01"


@pytest.fixture
def two(shop):
    """A shop with two stores: shop.first and shop.second."""
    shop.first = shop.ok("GET", "/api/me")["stores"][0]["id"]
    shop.second = shop.ok("POST", "/api/stores", json={"name": "Station Road"})["id"]
    return shop


def at(store):
    return {"headers": {"X-Store": store}}


def person(shop, username, role, store):
    shop.ok("POST", "/api/users", json={
        "username": username, "name": username, "role_id": shop.role(role), "store_id": store,
        "password": PASSWORD,
    })
    return shop.sign_in(username)


def stock_at(shop, store, name="Soap"):
    return next(r for r in shop.ok("GET", "/api/stock", **at(store)) if r["name"] == name)["stock"]


def add_stock(shop, item, store, qty):
    shop.ok("POST", "/api/stock/corrections", **at(store), json={
        "id": str(uuid4()), "item_id": item["id"], "change": qty, "reason": "Stock count"})


def send(shop, item, qty, who=None, to=None, store=None, transfer_id=None):
    body = {"id": transfer_id or str(uuid4()), "to_store": to or shop.second,
            "lines": [{"item_id": item["id"], "qty": qty}]}
    return shop.ok("POST", "/api/transfers", who, json=body, **at(store or shop.first))


def test_each_store_has_its_own_stock_bills_and_cash(two):
    soap = two.item("Soap", price=10000)
    add_stock(two, soap, two.first, 5000)
    add_stock(two, soap, two.second, 3000)
    cashier = person(two, "ravi", "Cashier", two.second)
    two.sell((soap, 1000), who=cashier)
    assert stock_at(two, two.first) == 5000
    assert stock_at(two, two.second) == 2000
    assert two.stock()["Soap"] == 7000
    seen = [two.ok("GET", "/api/closing", **at(s))["now"]["expected"] for s in (two.first, two.second)]
    assert seen == [0, 10000]
    assert two.ok("GET", "/api/bills", **at(two.first)) == []
    assert [b["store"] for b in two.ok("GET", "/api/bills")] == ["Station Road"]
    report = two.ok("GET", "/api/reports/today", **at(two.first))
    assert (report["bills"], two.ok("GET", "/api/reports/today")["bills"]) == (0, 1)


def test_a_change_needs_one_store(two):
    soap = two.item("Soap")
    correction = {"id": str(uuid4()), "item_id": soap["id"], "change": 1000, "reason": "Count"}
    reply = two.owner.post("/api/stock/corrections", json=correction)
    assert reply.status_code == 422 and "store" in reply.json()["detail"]
    assert two.owner.get("/api/closing").status_code == 422
    assert two.owner.get("/api/stock", **at(str(uuid4()))).status_code == 404


def test_counting_sets_only_that_store(two):
    soap = two.item("Soap")
    add_stock(two, soap, two.first, 5000)
    two.ok("POST", "/api/stock/corrections", **at(two.second), json={
        "id": str(uuid4()), "item_id": soap["id"], "counted": 4000, "reason": "Stock count"})
    assert (stock_at(two, two.first), stock_at(two, two.second)) == (5000, 4000)


def test_someone_limited_to_a_store_sees_nothing_of_the_other(two):
    soap = two.item("Soap")
    add_stock(two, soap, two.first, 5000)
    bill = two.sell((soap, 1000), who=person(two, "ravi", "Cashier", two.first))
    manager = person(two, "meena", "Manager", two.second)
    assert manager.get("/api/stock").json()[0]["stock"] == 0
    assert manager.get("/api/bills").json() == []
    assert manager.get(f"/api/bills/{bill['id']}").status_code == 404
    assert manager.get("/api/stock/moves").json() == []
    assert manager.get("/api/stock", **at(two.first)).status_code == 403
    assert manager.get(f"/api/counter-data?code={two.counter}").status_code == 403
    held = manager.get("/api/me").json()
    assert held["store_id"] == two.second
    assert not {"reports.gst.view", "stores.list.edit"} & set(held["permissions"])
    # They manage only their own store's cashiers.
    ravi = two.add("everywhere")
    assert [u["username"] for u in manager.get("/api/users").json()] == ["meena"]
    assert manager.patch(f"/api/users/{ravi}", json={"active": False}).status_code == 404
    new = {"username": "asha", "name": "Asha", "role_id": two.role("Cashier"), "password": PASSWORD}
    assert manager.post("/api/users", json=new).status_code == 403
    assert manager.post("/api/users", json=new | {"store_id": two.second}).status_code == 201


def test_database_itself_keeps_stores_apart(two):
    soap = two.item("Soap")
    add_stock(two, soap, two.first, 5000)
    business = two.ok("GET", "/api/business")["id"]
    with psycopg.connect(os.environ["DATABASE_URL"]) as db:
        db.execute("SELECT set_config('app.business_id', %s, true), "
                   "set_config('app.store_id', %s, true)", (business, two.second))
        assert db.execute("SELECT count(*) FROM stock_moves").fetchone() == (0,)
        user = db.execute("SELECT id FROM users").fetchone()[0]
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute("INSERT INTO stock_moves (business_id, store_id, item_id, qty, kind, user_id) "
                       "VALUES (%s, %s, %s, 1, 'opening', %s)",
                       (business, two.first, soap["id"], user))


def test_an_owner_cannot_be_limited(two):
    owner = two.ok("GET", "/api/me")["id"]
    assert two.owner.patch(f"/api/users/{owner}", json={"store_id": two.second}).status_code == 409


def test_bills_still_arrive_after_the_cashier_moved_to_another_store(two):
    soap = two.item("Soap")
    ravi = person(two, "ravi", "Cashier", two.first)
    late = two.bill((soap, 1000), who=ravi)
    ravi_id = two.ok("GET", "/api/me", ravi)["id"]
    two.ok("PATCH", f"/api/users/{ravi_id}", json={"store_id": two.second})
    assert two.send(late, who=ravi) == ["saved"]
    assert two.send(late, who=ravi) == ["already_saved"]
    assert (stock_at(two, two.first), stock_at(two, two.second)) == (-1000, 0)


def test_one_device_gets_a_separate_series_in_each_store(two):
    counter = {"name": "Front", "device_id": str(uuid4())}
    codes = [
        two.ok("POST", "/api/counters", json=counter, **at(store))["code"]
        for store in (two.first, two.second, two.first)
    ]
    assert codes == ["S1", "S2", "S1"]
    data = two.ok("GET", "/api/counter-data?code=S2")
    assert data["store"]["name"] == "Station Road"


def test_transfer_moves_stock_when_sent_and_when_received(two):
    soap = two.item("Soap")
    add_stock(two, soap, two.first, 5000)
    sent = send(two, soap, 3000)
    assert send(two, soap, 3000, transfer_id=sent["id"]) == sent
    assert (stock_at(two, two.first), stock_at(two, two.second)) == (2000, 0)
    waiting = next(r for r in two.ok("GET", "/api/stock", **at(two.second)))
    assert waiting["on_the_way"] == 3000
    path = f"/api/transfers/{sent['id']}"
    lines = {"lines": [{"line": 1, "qty": 2500}], "note": "Half a box broken"}
    assert two.owner.post(f"{path}/receive", json=lines, **at(two.first)).status_code == 403
    too_many = {"lines": [{"line": 1, "qty": 3001}]}
    assert two.owner.post(f"{path}/receive", json=too_many, **at(two.second)).status_code == 422
    two.ok("POST", f"{path}/receive", json=lines, **at(two.second))
    assert (stock_at(two, two.first), stock_at(two, two.second)) == (2000, 2500)
    assert two.owner.post(f"{path}/receive", json={}, **at(two.second)).status_code == 409
    assert two.owner.post(f"{path}/cancel", **at(two.first)).status_code == 409
    listed = two.ok("GET", f"/api/transfers?{TODAY}")
    assert listed == []  # Finished, and sent outside this period.
    found = two.ok("GET", path)
    assert (found["state"], found["missing"], found["lines"][0]["received"]) == ("received", 500, 2500)


def test_cancelled_transfer_puts_the_stock_back(two):
    soap = two.item("Soap")
    add_stock(two, soap, two.first, 5000)
    sent = send(two, soap, 3000)
    assert [t["id"] for t in two.ok("GET", f"/api/transfers?{TODAY}")] == [sent["id"]]
    two.ok("POST", f"/api/transfers/{sent['id']}/cancel", **at(two.first))
    assert (stock_at(two, two.first), stock_at(two, two.second)) == (5000, 0)
    assert two.ok("GET", "/api/stock")[0]["on_the_way"] == 0


def test_only_the_two_stores_see_a_transfer(two):
    third = two.ok("POST", "/api/stores", json={"name": "Market"})["id"]
    soap = two.item("Soap")
    sent = send(two, soap, 1000)
    here, elsewhere = person(two, "a1", "Manager", two.second), person(two, "a2", "Manager", third)
    assert here.get(f"/api/transfers/{sent['id']}").status_code == 200
    assert elsewhere.get(f"/api/transfers/{sent['id']}").status_code == 404
    assert elsewhere.post(f"/api/transfers/{sent['id']}/receive", json={}).status_code == 404


def test_dues_are_shared_but_a_payment_belongs_to_its_store(two):
    customer = two.party("customer", "Kiran", opening=50000)
    payment = str(uuid4())
    two.ok("POST", f"/api/customers/{customer}/payments", **at(two.first),
           json={"id": payment, "method": "cash", "amount": 20000})
    manager = person(two, "meena", "Manager", two.second)
    ledger = manager.get(f"/api/customers/{customer}").json()
    assert ledger["balance"] == 30000 and len(ledger["entries"]) == 2
    path = f"/api/customers/{customer}/payments/{payment}/cancel"
    assert manager.post(path).status_code == 409
    assert two.balance("customer", customer) == 30000
    two.ok("POST", path)
    assert two.balance("customer", customer) == 50000


def test_same_supplier_bill_is_refused_in_any_store(two):
    soap, supplier = two.item("Soap"), two.party("supplier", "HUL")
    def buy(store):
        return two.owner.post("/api/purchases", **at(store), json={
            "id": str(uuid4()), "supplier_id": supplier, "supplier_ref": "A-1",
            "supplier_date": "2026-12-01", "total": 7000,
            "lines": [{"item_id": soap["id"], "qty": 1000, "price": 7000, "gst_bp": 0}]})
    assert buy(two.first).status_code == 201
    assert buy(two.second).status_code == 409


def test_stores_of_another_business_cannot_be_used(two, other_shop):
    theirs = other_shop.ok("GET", "/api/me")["stores"][0]["id"]
    assert two.owner.get("/api/stock", **at(theirs)).status_code == 404
    body = {"username": "x1", "name": "X", "role_id": two.role("Cashier"), "password": PASSWORD}
    assert two.owner.post("/api/users", json=body | {"store_id": theirs}).status_code == 404
    soap = two.item("Soap")
    transfer = {"id": str(uuid4()), "to_store": theirs, "lines": [{"item_id": soap["id"], "qty": 1000}]}
    assert two.owner.post("/api/transfers", json=transfer, **at(two.first)).status_code == 404
