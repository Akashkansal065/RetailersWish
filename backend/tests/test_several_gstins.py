"""A business with a store in another state, which has its own GSTIN."""

from datetime import timedelta
from uuid import uuid4

import pytest
from conftest import PASSWORD
from test_gst_match import GUPTA, file, invoice, upload
from test_stores import add_stock, at, person, send

from app import gstn
from app.core import today

HOME, AWAY = "27ABCDE1234F1Z5", "24ABCDE1234F1ZB"  # Maharashtra and Gujarat, with one PAN
MONTH = f"start={today().replace(day=1)}&end={today()}"


@pytest.fixture
def two(shop):
    shop.regular_gst(HOME)
    shop.first = shop.ok("GET", "/api/me")["stores"][0]["id"]
    shop.ok("PATCH", f"/api/stores/{shop.first}", json={"address": "1 MG Road", "city": "Pune", "pincode": "411001"})
    shop.second = shop.ok("POST", "/api/stores", json={
        "name": "Surat", "gstin": AWAY, "address": "2 Ring Road", "city": "Surat", "pincode": "395002"})["id"]
    shop.soap = shop.item("Soap", 11800, 1800, cost=8000, hsn="3401")
    add_stock(shop, shop.soap, shop.first, 10000)
    return shop


def books(shop):
    return {row["code"]: row["balance"] for row in shop.ok("GET", f"/api/accounts?day={today()}")["accounts"] if row["balance"]}


def test_a_store_bills_under_its_own_gstin(two):
    assert two.ok("GET", "/api/business", **at(two.second))["gstin"] == AWAY
    assert two.ok("GET", "/api/business", **at(two.first))["state_code"] == "27"
    assert two.ok("GET", "/api/business?whole=true", **at(two.second))["gstin"] == HOME
    cashier = person(two, "ravi", "Cashier", two.second)
    here = two.sell((two.soap, 1000), who=cashier, place="24")
    counter = two.ok("GET", f"/api/counter-data?code={two.counter}", cashier)["business"]
    assert (counter["gstin"], counter["state_code"]) == (AWAY, "24")
    bill = two.ok("GET", f"/api/bills/{here['id']}")
    assert (bill["own_gstin"], bill["cgst"], bill["igst"]) == (AWAY, 900, 0)
    assert "Check whether IGST applies" not in bill["flags"]
    # Its credit note is in a series of its own, so that the other GSTIN's return has no gap.
    two.ok("POST", "/api/returns", json={"id": str(uuid4()), "bill_id": here["id"], "lines": [{"line": 1, "qty": 1000}],
                                              "refunds": [{"method": "cash", "amount": 11800}]})
    documents = two.ok("GET", f"/api/reports/gst?{MONTH}&gstin={AWAY}")["documents"]
    assert {(row["kind"], row["missing"]) for row in documents} == {("sale", 0), ("sale_return", 0)}
    assert next(row["series"] for row in documents if row["kind"] == "sale_return") == "CN24"
    assert two.ok("GET", f"/api/reports/gst?{MONTH}&gstin={HOME}")["documents"] == []


def test_the_gstins_must_belong_together(two):
    patch = two.owner.patch
    assert patch(f"/api/stores/{two.second}", json={"gstin": "24AAAAA0000A1Z5"}).status_code == 422
    assert patch("/api/business", json={"gst_scheme": "unregistered", "gstin": None}).status_code == 409
    two.ok("PATCH", f"/api/stores/{two.second}", json={"gstin": "29ABCDE1234F1Z1"})  # no bills yet
    two.ok("PATCH", f"/api/stores/{two.second}", json={"gstin": AWAY})
    send(two, two.soap, 1000)
    assert patch(f"/api/stores/{two.second}", json={"gstin": None}).status_code == 409
    assert patch(f"/api/stores/{two.first}", json={"gstin": AWAY}).status_code == 409
    two.ok("PATCH", f"/api/stores/{two.second}", json={"gstin": "24ABCDE1234F2ZA"})  # a typing mistake put right
    two.ok("PATCH", f"/api/stores/{two.second}", json={"name": "Surat City"})


def test_goods_for_another_gstin_are_a_sale_with_gst(two):
    sent = send(two, two.soap, 4000)
    assert sent["number"].startswith("TI/")
    one = two.ok("GET", f"/api/transfers/{sent['id']}")
    assert (one["gstin"], one["to_gstin"]) == (HOME, AWAY)
    assert [(line["taxable"], line["cgst"], line["igst"]) for line in one["lines"]] == [(32000, 0, 5760)]
    assert (books(two)["out_igst"], books(two)["gst_on_way"]) == (-5760, 5760)
    # One of the four got lost, so its GST cannot be claimed.
    two.ok("POST", f"/api/transfers/{sent['id']}/receive", json={"lines": [{"line": 1, "qty": 3000}], "note": "One broke"}, **at(two.second))
    now = books(two)
    assert (now["out_igst"], now["in_igst"], now["expense:GST that cannot be claimed"]) == (-5760, 4320, 1440)
    assert "gst_on_way" not in now
    lost = next(row for row in two.ok("GET", f"/api/reports/stores?{MONTH}") if row["id"] == two.second)
    assert lost["expenses"] == [{"name": "GST that cannot be claimed", "amount": 1440}]
    assert "GST that cannot be claimed" in two.owner.get(f"/api/reports/tally?{MONTH}&what=vouchers").text
    assert sum(now.values()) == 0
    home, away = (two.ok("GET", f"/api/reports/gstr3b?{MONTH}&gstin={gstin}") for gstin in (HOME, AWAY))
    assert (home["outward"]["igst"], home["credit"]["other"]["igst"], home["to_pay"]["cash"]["igst"]) == (5760, 0, 5760)
    assert (away["outward"]["igst"], away["credit"]["other"]["igst"], away["to_pay"]["credit_left"]["igst"]) == (0, 4320, 4320)
    assert home["to_other_states"] == []  # Only customers without a GSTIN are listed there.
    made = two.ok("GET", f"/api/reports/gstr1?{MONTH}&gstin={HOME}")["file"]
    [customer] = made["b2b"]
    assert (made["gstin"], customer["ctin"], customer["inv"][0]["pos"], customer["inv"][0]["val"]) == (HOME, AWAY, "24", 377.6)
    assert made["hsn"]["hsn_b2b"][0]["txval"] == 320
    assert made["doc_issue"]["doc_det"][0]["docs"][0]["totnum"] == 1
    assert "b2b" not in two.ok("GET", f"/api/reports/gstr1?{MONTH}&gstin={AWAY}")["file"]


def test_stores_of_one_gstin_send_goods_without_tax(two):
    third = two.ok("POST", "/api/stores", json={"name": "Nashik"})["id"]
    sent = send(two, two.soap, 1000, to=third)
    one = two.ok("GET", f"/api/transfers/{sent['id']}")
    assert sent["number"].startswith("T/") and one["gstin"] is None and one["lines"][0]["igst"] == 0
    assert "out_igst" not in books(two)


def test_a_cancelled_invoice_leaves_nothing_behind(two):
    sent = send(two, two.soap, 1000)
    two.ok("POST", f"/api/transfers/{sent['id']}/cancel", **at(two.first))
    assert not {"out_igst", "gst_on_way"} & set(books(two))
    gst = two.ok("GET", f"/api/reports/gst?{MONTH}&gstin={HOME}")
    assert gst["b2b"] == [] and gst["hsn"] == []
    assert [(row["count"], row["missing"]) for row in gst["documents"]] == [(0, 1)]


def test_an_invoice_of_last_month_cannot_be_cancelled(two, admin):
    sent = send(two, two.soap, 1000)
    admin.execute("ALTER TABLE transfers DISABLE TRIGGER keep_ledger")
    admin.execute("UPDATE transfers SET at = at - interval '32 days' WHERE id = %s", (sent["id"],))
    admin.execute("ALTER TABLE transfers ENABLE TRIGGER keep_ledger")
    reply = two.owner.post(f"/api/transfers/{sent['id']}/cancel", headers={"X-Store": two.first})
    assert reply.status_code == 409 and "earlier month" in reply.json()["detail"]


def test_an_item_without_cost_waits(two):
    comb = two.item("Comb", 1000, 1800)
    reply = two.owner.post("/api/transfers", headers={"X-Store": two.first}, json={
        "id": str(uuid4()), "to_store": two.second, "lines": [{"item_id": comb["id"], "qty": 1000}]})
    assert reply.status_code == 422 and "Comb" in reply.json()["detail"]


def test_a_composition_shop_keeps_goods_in_its_state(two):
    two.ok("PATCH", "/api/business", json={"gst_scheme": "composition"})
    reply = two.owner.post("/api/transfers", headers={"X-Store": two.first}, json={
        "id": str(uuid4()), "to_store": two.second, "lines": [{"item_id": two.soap["id"], "qty": 1000}]})
    assert reply.status_code == 422 and "composition" in reply.json()["detail"]
    sheet = two.ok("GET", f"/api/reports/cmp08?{MONTH}&gstin={AWAY}")
    assert (sheet["sales"], sheet["gstin"], len(sheet["gstins"])) == (0, AWAY, 2)


def test_each_gstin_matches_its_own_list(two):
    supplier = two.party("supplier", "Gupta", gstin=GUPTA)
    day = today().replace(day=1) - timedelta(days=5)
    for store, ref in ((two.first, "A-1"), (two.second, "B-1")):
        two.ok("POST", "/api/purchases", **at(store), json={
            "id": str(uuid4()), "supplier_id": supplier, "supplier_ref": ref, "supplier_date": str(day),
            "lines": [{"item_id": two.soap["id"], "qty": 1000, "price": 10000, "gst_bp": 1800}], "total": 11800})
    month = str(day.replace(day=1))
    assert upload(two, file({GUPTA: [invoice("A-1", 100, day=day)]}, day=day, gstin=HOME)).status_code == 201
    assert upload(two, file({GUPTA: [invoice("B-1", 100, day=day)]}, day=day, gstin=AWAY)).status_code == 201
    assert upload(two, file({}, day=day, gstin="29ABCDE1234F1Z1")).status_code == 422
    for gstin, number in ((HOME, "A-1"), (AWAY, "B-1")):
        found = two.ok("GET", f"/api/gst-match?month={month}&gstin={gstin}")
        assert [(row["number"], row["state"]) for row in found["rows"]] == [(number, "matched")]
        assert found["missing"] == []
    # The store that is chosen decides when nothing else is said.
    assert two.ok("GET", "/api/gst-match", **at(two.second))["gstin"] == AWAY
    two.ok("POST", f"/api/gst-match/choices?gstin={AWAY}", json=[{"key": found["rows"][0]["key"], "choice": "accept"}])


def test_goods_from_the_other_store_are_on_the_portals_list(two):
    sent = send(two, two.soap, 1000)
    two.ok("POST", f"/api/transfers/{sent['id']}/receive", json={}, **at(two.second))
    row = invoice(sent["number"], 80, day=today(), cgst=0, sgst=0, igst=14.4)
    assert upload(two, file({HOME: [row]}, day=today(), gstin=AWAY)).status_code == 201
    [found] = two.ok("GET", f"/api/gst-match?gstin={AWAY}")["rows"]
    assert (found["state"], found["ours"]["kind"]) == ("matched", "transfer")
    two.ok("POST", f"/api/gst-match/choices?gstin={AWAY}", json=[{"key": found["key"], "choice": "accept", "document_id": found["ours"]["id"]}])


def test_credit_given_back_belongs_to_one_gstin(two):
    two.ok("POST", "/api/credit-reversals", json={
        "id": str(uuid4()), "day": str(today()), "cgst": 500, "sgst": 500, "note": "Exempt goods", "gstin": AWAY})
    end = MONTH.rsplit("=", 1)[0] + f"={(today().replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)}"
    assert two.ok("GET", f"/api/reports/gstr3b?{end}&gstin={AWAY}")["given_back"]["cgst"] == 500
    assert two.ok("GET", f"/api/reports/gstr3b?{end}&gstin={HOME}")["given_back"]["cgst"] == 0


def test_the_e_invoice_of_goods_for_the_other_store(two, monkeypatch):
    sent = send(two, two.soap, 1000)
    listed = two.ok("GET", f"/api/einvoices?{MONTH}")
    [one] = listed["documents"]
    assert (one["id"], one["kind"], one["missing"]) == (sent["id"], "transfer", [])
    paper = listed["files"][HOME][0]
    assert (paper["SellerDtls"]["Gstin"], paper["BuyerDtls"]["Gstin"], paper["ValDtls"]["IgstVal"]) == (HOME, AWAY, 14.4)
    # Each GSTIN has a login of its own.
    two.ok("PUT", f"/api/connections/keys/einvoice.username:{AWAY}", json={"value": "surat"})
    assert two.owner.put("/api/connections/keys/einvoice.username:29ABCDE1234F1Z1", json={"value": "x"}).status_code == 404
    assert two.owner.put(f"/api/connections/keys/razorpay.key_id:{AWAY}", json={"value": "x"}).status_code == 404
    assert [service.get("gstin") for service in two.ok("GET", "/api/connections")["services"]][-1] == AWAY
    monkeypatch.setattr(gstn, "register", lambda caller, body: {"number": "a" * 64, "ack": "1", "day": today(), "qr": "x"})
    two.ok("POST", f"/api/einvoices/{sent['id']}/send")
    assert two.ok("GET", f"/api/transfers/{sent['id']}")["codes"][0]["number"] == "a" * 64
    assert two.owner.post(f"/api/transfers/{sent['id']}/cancel", headers={"X-Store": two.first}).status_code == 409
    trip = {"to_address": "2 Ring Road", "to_city": "Surat", "to_pincode": "395002", "km": 0, "vehicle": "MH12AB1234"}
    [way] = two.ok("POST", f"/api/transfers/{sent['id']}/eway-file", json=trip)["billLists"]
    assert (way["docType"], way["toGstin"], way["toStateCode"], way["igstValue"]) == ("INV", AWAY, 24, 14.4)


def test_the_cost_stays_hidden(two):
    sent = send(two, two.soap, 1000)
    two.ok("POST", "/api/users", json={"username": "mina", "name": "Mina", "password": PASSWORD,
                                       "role_id": two.new_role("Store help", "stock.transfers.view")})
    clerk = two.sign_in("mina")
    assert not {"cost", "taxable", "igst"} & set(two.ok("GET", f"/api/transfers/{sent['id']}", clerk)["lines"][0])
