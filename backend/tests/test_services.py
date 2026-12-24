"""Repairs, daily deliveries, claims, licences, targets, places of visits and crates."""

from datetime import timedelta
from uuid import uuid4

from test_insights import buy

from app.core import today


def test_a_repair_from_start_to_end(shop):
    screen = shop.item("Screen", 200000)
    body = {"id": str(uuid4()), "kind": "repair", "party_name": "Ravi", "phone": "98110", "thing": "Phone",
            "wanted": "Broken screen", "lines": [{"item_id": screen["id"], "qty": 1000, "price": 200000}]}
    saved = shop.ok("POST", "/api/workshop", json=body)
    assert shop.ok("POST", "/api/workshop", json=body) == saved and saved["number"].startswith("RP/")
    path = f"/api/workshop/{body['id']}"
    del body["id"], body["kind"]
    shop.ok("PUT", path, json={**body, "promised": str(today()), "measures": [["Waist", "34"]]})
    shop.ok("POST", path + "/steps", json={"state": "ready", "note": "Tested"})
    found = shop.ok("GET", path)
    assert ([s["state"] for s in found["steps"]], found["state"], found["measures"], found["lines"][0]["price"]) == (
        ["received", "ready"], "ready", [["Waist", "34"]], 200000)
    shop.ok("POST", path + "/steps", json={"state": "given_back"})
    assert shop.ok("GET", "/api/workshop") == [] and len(shop.ok("GET", "/api/workshop?over=true")) == 1
    wrong = {**body, "lines": [{"item_id": str(uuid4()), "qty": 1000, "price": 1}]}
    assert shop.owner.put(path, json=wrong).status_code == 404


def test_daily_deliveries(shop):
    milk, meena = shop.item("Milk", 6000), shop.party("customer", "Meena")
    start = today() - timedelta(days=9)
    order = {"id": str(uuid4()), "party_id": meena, "item_id": milk["id"], "qty": 2000, "starts": str(start)}
    shop.ok("POST", "/api/rounds/orders", json=order)

    def due():
        rows = shop.ok("GET", f"/api/rounds/to-bill?until={today()}")
        return rows[0]["lines"][0]["qty"] if rows else 0

    assert due() == 20000 and [r["qty"] for r in shop.ok("GET", "/api/rounds")] == [2000]
    mark = {"order_id": order["id"], "day": str(start), "qty": 5000}
    shop.ok("POST", "/api/rounds/marks", json=mark)
    shop.ok("POST", "/api/rounds/marks", json={**mark, "qty": 0})  # The newest mark counts.
    assert due() == 18000
    path = f"/api/rounds/orders/{order['id']}"
    shop.ok("PATCH", path, json={"paused_from": str(today() - timedelta(days=1)), "paused_until": str(today())})
    assert due() == 14000 and shop.ok("GET", "/api/rounds") == []
    assert shop.owner.patch(path, json={"paused_from": None}).status_code == 422
    done = {"party_id": meena, "until": str(today() - timedelta(days=5))}
    shop.ok("POST", "/api/rounds/billed", json=done)
    assert shop.owner.post("/api/rounds/billed", json=done).status_code == 409
    assert due() == 6000
    assert shop.owner.post("/api/rounds/marks", json=mark).status_code == 409
    shop.ok("POST", f"/api/rounds/billed/{meena}/undo")
    assert due() == 14000


def test_weekdays(shop):
    order = {"id": str(uuid4()), "party_id": shop.party("customer", "Meena"), "item_id": shop.item("Paper")["id"],
             "qty": 1000, "days": [7], "starts": str(today() - timedelta(days=13))}
    shop.ok("POST", "/api/rounds/orders", json=order)
    assert shop.ok("GET", f"/api/rounds/to-bill?until={today()}")[0]["lines"][0]["days"] == 2


def test_claims_wait_for_the_supplier(shop):
    soap = shop.item("Soap")
    buy(shop, soap, shop.party("supplier", "Mehta"), 5000)
    purchase = shop.ok("GET", f"/api/purchases?start={today()}&end={today()}")[0]["id"]
    back = shop.ok("POST", "/api/purchase-returns", json={
        "id": str(uuid4()), "purchase_id": purchase, "lines": [{"line": 1, "qty": 1000}]})
    assert [(c["supplier"], c["total"], c["expiry"]) for c in shop.ok("GET", "/api/claims")] == [("Mehta", 5000, False)]
    shop.ok("POST", f"/api/claims/{back['id']}", json={"state": "accepted"})
    assert shop.ok("GET", "/api/claims") == [] and shop.ok("GET", "/api/claims?state=all")[0]["state"] == "accepted"
    assert shop.owner.post(f"/api/claims/{purchase}", json={"state": "accepted"}).status_code == 404


def test_licences_that_end(shop):
    store = shop.ok("GET", "/api/stores")[0]["id"]
    shop.ok("PATCH", f"/api/stores/{store}", json={"fssai_until": str(today() + timedelta(days=30))})
    shop.party("supplier", "Mehta", licence_until=str(today() - timedelta(days=1)))
    shop.party("customer", "Far away", licence_until=str(today() + timedelta(days=90)))
    assert [(r["of"], r["what"]) for r in shop.ok("GET", "/api/licences")] == [
        ("supplier", "Drug licence"), ("store", "FSSAI licence")]
    assert len(shop.ok("GET", "/api/reports/today")["licences"]) == 2


def test_targets(shop):
    asha = str(uuid4())
    shop.ok("POST", "/api/salespeople", json={"id": asha, "name": "Asha"})
    for amount in (100, 500000):
        shop.ok("POST", "/api/targets", json={"salesperson_id": asha, "month": str(today()), "amount": amount})
    shop.sell((shop.item("Soap", 5000), 1000), salesperson_id=asha)
    assert [(t["name"], t["target"], t["sold"]) for t in shop.ok("GET", f"/api/targets?month={today()}")] == [
        ("Asha", 500000, 5000)]


def test_crates(shop):
    crate, meena = str(uuid4()), shop.party("customer", "Meena")
    shop.ok("POST", "/api/crates/kinds", json={"id": crate, "name": "Blue crate"})
    for count in (10, -4):
        body = {"id": str(uuid4()), "party_id": meena, "kind_id": crate, "count": count}
        shop.ok("POST", "/api/crates", json=body)
        shop.ok("POST", "/api/crates", json=body)
    found = shop.ok("GET", "/api/crates")
    assert [(h["customer"], h["count"]) for h in found["held"]] == [("Meena", 6)] and len(found["moves"]) == 2


def test_crate_deposits(shop):
    crate, meena = str(uuid4()), shop.party("customer", "Meena")
    shop.ok("POST", "/api/crates/kinds", json={"id": crate, "name": "Blue crate"})
    shop.ok("PATCH", f"/api/crates/kinds/{crate}", json={"deposit": 10000})

    def move(count, deposit, method, wanted=204, **more):
        body = {"id": str(uuid4()), "party_id": meena, "kind_id": crate, "count": count, "deposit": deposit, "method": method}
        for _ in range(2):  # Sending the same again changes nothing.
            reply = shop.owner.post("/api/crates", json=body | more)
            assert reply.status_code == wanted, reply.text

    def books():
        found = {one["code"]: one["balance"] for one in shop.ok("GET", "/api/accounts")["accounts"] if one["balance"]}
        assert sum(found.values()) == 0
        return found

    move(10, 100000, "cash")
    move(5, 50000, "dues")
    assert books() == {"cash": 100000, "customers": 50000, "crate_deposits": -150000}
    assert shop.balance("customer", meena) == 50000
    move(-4, -40000, "upi")
    move(-5, -50000, "dues")
    move(-1, -10000, "kept")
    assert books() == {"cash": 100000, "upi": -40000, "crate_deposits": -50000, "other_income": -10000}
    found = shop.ok("GET", "/api/crates")
    assert [(h["count"], h["deposit"]) for h in found["held"]] == [(5, 50000)] and found["kinds"][0]["deposit"] == 10000
    move(-5, -50100, "cash", 409)
    move(0, 0, "", 422)
    move(1, 100, "", 422)
    move(1, 100, "kept", 422)
    move(1, 0, "", 404, kind_id=str(uuid4()))
    day = shop.ok("GET", f"/api/daybook?start={today()}&end={today()}")["entries"]
    assert {(e["kind"], e["party"]) for e in day} == {("crate_deposit", "Meena")}
    assert shop.owner.post(f"/api/privacy-erase/{meena}").status_code == 409  # The shop still has her money.
    move(-5, -50000, "cash")
    assert shop.ok("GET", "/api/crates")["held"] == [] and shop.owner.post(f"/api/privacy-erase/{meena}").is_success
