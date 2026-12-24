"""Packing bulk goods into packets."""

from uuid import uuid4

from test_insights import buy


def test_packets_cost_what_went_into_them(shop):
    sack, bag = shop.item("Sugar loose", 5000, unit="KGS"), shop.item("Sugar 500 g", 3000)
    buy(shop, sack, shop.party("supplier", "Mehta"), 4000, 50000)
    body = {"id": str(uuid4()), "from_item": sack["id"], "from_qty": 10000, "to_item": bag["id"], "to_qty": 20000}
    shop.ok("POST", "/api/repacks", json=body)
    shop.ok("POST", "/api/repacks", json=body)
    assert shop.stock() == {"Sugar loose": 40000, "Sugar 500 g": 20000}
    cost = {i["name"]: i["avg_cost"] for i in shop.ok("GET", "/api/items")}
    assert cost == {"Sugar loose": 4000, "Sugar 500 g": 2000}
    assert [r["to_name"] for r in shop.ok("GET", "/api/repacks")] == ["Sugar 500 g"]
    too_much = {**body, "id": str(uuid4()), "from_qty": 41000}
    assert shop.owner.post("/api/repacks", json=too_much).status_code == 409


def test_scale_codes_belong_to_one_item(shop):
    shop.item("Rice", scale_code="00012")
    assert shop.owner.post("/api/items", json={"name": "Dal", "price": 1, "scale_code": "00012"}).status_code == 409
    shop.ok("PATCH", "/api/business", json={"scale_prefix": "21", "scale_holds": "price"})
    assert shop.owner.patch("/api/business", json={"scale_prefix": "20"}).status_code == 422
    counter = shop.ok("POST", "/api/counters", json={"name": "Front", "device_id": str(uuid4())})["code"]
    found = shop.ok("GET", f"/api/counter-data?code={counter}")
    assert (found["business"]["scale_prefix"], found["items"][0]["scale_code"]) == ("21", "00012")
