"""What leaves the shop: e-invoice and e-way bill files, and the online page."""

from uuid import uuid4

from fastapi.testclient import TestClient

from app.core import today

DAY = str(today())
PERIOD = f"start={DAY}&end={DAY}"
BUYER = "29AAAAA0000A1Z5"


def order(*lines, **more):
    return {"id": str(uuid4()), "name": "Kiran", "phone": "98200 11111", "address": "12 Hill Road",
            "lines": [{"item_id": item["id"], "qty": qty} for item, qty in lines], **more}


def test_online_page_shows_only_what_the_shop_opened(shop, other_shop):
    soap = shop.item("Soap", 4600, cost=3000, opening=5000, online=True)
    shop.item("Secret", 100)
    visitor = TestClient(shop.app)
    path = f"/api/shop/{shop.code}"
    assert visitor.get(path).status_code == 404
    shop.ok("PATCH", "/api/business", json={"online": "chosen", "online_note": "Free delivery"})
    page = visitor.get(path).json()
    assert [one["name"] for one in page["items"]] == ["Soap"]
    assert set(page["items"][0]) == {"id", "name", "unit", "price", "mrp", "category", "brand", "style", "size", "colour", "available", "photo"}
    assert page["items"][0]["available"] is True
    assert visitor.get(f"/api/shop/{other_shop.code}").status_code == 404
    first = order((soap, 2000))
    for _ in range(2):  # A repeat after a lost answer is one order.
        assert visitor.post(f"{path}/orders", json=first).json() == {"total": 9200}
    [seen] = shop.ok("GET", f"/api/online-orders?{PERIOD}")
    assert (seen["state"], seen["total"], seen["lines"][0]["price"]) == ("new", 9200, 4600)
    assert other_shop.ok("GET", f"/api/online-orders?{PERIOD}") == []
    shop.ok("POST", f"/api/online-orders/{seen['id']}/end", json={"kind": "taken"})
    assert shop.owner.post(f"/api/online-orders/{seen['id']}/end", json={"kind": "declined"}).status_code == 409
    shop.ok("PATCH", "/api/business", json={"online": "all"})
    assert len(visitor.get(path).json()["items"]) == 2


def test_online_orders_are_checked_and_limited(shop, other_shop):
    soap, theirs = shop.item("Soap", 4600), other_shop.item("Theirs")
    hidden = shop.item("Hidden", 100)
    shop.ok("PATCH", f"/api/items/{soap['id']}", json={"online": True})
    shop.ok("PATCH", "/api/business", json={"online": "chosen"})
    visitor = TestClient(shop.app)
    path = f"/api/shop/{shop.code}/orders"
    for wrong in (order((theirs, 1000)), order((hidden, 1000)), order(), order((soap, 1000), phone="1"),
                  order((soap, 1000), (soap, 1000)), order((soap, 0))):
        assert visitor.post(path, json=wrong).status_code == 422
    replies = [visitor.post(path, json=order((soap, 1000), phone=phone)).status_code
               for phone in ["98200 11111"] * 5 + ["+91 9820011111", "98200 22222"]]
    assert replies == [201] * 5 + [429, 201]


def big_bill(shop):
    shop.regular_gst()
    store = shop.ok("GET", "/api/stores")[0]["id"]
    shop.ok("PATCH", f"/api/stores/{store}", json={"address": "1 Main Road", "city": "Pune", "pincode": "411001"})
    fridge = shop.item("Fridge", 11800000, 1800, hsn="8418", unit="Nos")
    ravi = shop.party("customer", "Ravi", gstin=BUYER)
    return ravi, shop.sell((fridge, 1000), party=ravi, party_name="Ravi", party_gstin=BUYER, place="29", interstate=True)


def test_einvoice_file(shop):
    ravi, bill = big_bill(shop)
    found = shop.ok("GET", f"/api/einvoices?{PERIOD}")
    assert found["file"] == []
    assert found["documents"][0]["missing"] == ["address and town and PIN code of the customer"]
    shop.ok("PATCH", f"/api/customers/{ravi}", json={"address": "2 \"Hill\"\nRoad", "city": "Mysuru", "pincode": "570001"})
    [one] = shop.ok("GET", f"/api/einvoices?{PERIOD}")["file"]
    assert one["DocDtls"] == {"Typ": "INV", "No": bill["number"], "Dt": f"{today():%d/%m/%Y}"}
    assert one["BuyerDtls"] == {"Gstin": BUYER, "LglNm": "Ravi", "Pos": "29", "Addr1": "2 Hill Road", "Loc": "Mysuru", "Pin": 570001, "Stcd": "29"}
    [line] = one["ItemList"]
    assert (line["Unit"], line["UnitPrice"], line["AssAmt"], line["IgstAmt"], line["TotItemVal"]) == ("PCS", 100000, 100000, 18000, 118000)
    assert one["ValDtls"]["TotInvVal"] == 118000
    path = f"/api/documents/{bill['id']}/codes"
    assert shop.owner.post(path, json={"kind": "einvoice", "number": "abc"}).status_code == 422
    shop.ok("POST", path, json={"kind": "einvoice", "number": "a" * 64, "ack": "112", "day": DAY, "qr": "signed"})
    assert shop.ok("GET", f"/api/einvoices?{PERIOD}")["file"] == []
    assert shop.ok("GET", f"/api/bills/{bill['id']}")["codes"][0]["qr"] == "signed"
    shop.ok("POST", path, json={"kind": "einvoice", "number": ""})
    assert shop.ok("GET", f"/api/bills/{bill['id']}")["codes"] == []


def test_eway_file(shop):
    _, bill = big_bill(shop)
    assert shop.ok("GET", f"/api/eway/{bill['id']}")["missing"] == []
    trip = {"to_address": "2 Hill Road", "to_city": "Mysuru", "to_pincode": "570001", "km": 840}
    assert shop.owner.post(f"/api/eway/{bill['id']}/file", json=trip).status_code == 422
    [one] = shop.ok("POST", f"/api/eway/{bill['id']}/file", json=trip | {"vehicle": "mh 12 ab 1234"})["billLists"]
    assert (one["vehicleNo"], one["toStateCode"], one["totInvValue"], one["mainHsnCode"]) == ("MH12AB1234", 29, 118000, 8418)
    assert (one["itemList"][0]["igstRate"], one["itemList"][0]["cgstRate"]) == (18, 0)
