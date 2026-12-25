"""The books must always add up, whatever the shop does."""

import json
import xml.etree.ElementTree as ET
from datetime import timedelta
from uuid import uuid4

from app.core import today

DAY = str(today())
PERIOD = f"start={DAY}&end={DAY}"
MONTH = f"start={today().replace(day=1)}&end={DAY}"


def books(shop):
    return shop.ok("GET", f"/api/reports/books?{PERIOD}")


def balance(shop, code):
    return next(a["balance"] for a in shop.ok("GET", "/api/accounts")["accounts"] if a["code"] == code)


def busy_day(shop):
    """One of everything that touches money or stock."""
    shop.regular_gst()
    soap = shop.item("Soap", 11800, 1800, cost=8000, opening=20000, hsn="3401")
    rice = shop.item("Rice", 5000, cost=4000, opening=10000)
    meena = shop.party("customer", "Meena", opening=30000)
    gupta = shop.party("supplier", "Gupta", opening=50000, gstin="27AAAAA0000A1Z5")
    shop.ok("PATCH", "/api/business", json={"point_spend": 10000, "point_value": 100})
    first = shop.sell((soap, 5000), (rice, 1000), party=meena, paid=[("cash", 10000), ("upi", 20000)])
    purchase = str(uuid4())
    shop.ok("POST", "/api/purchases", json={
        "id": purchase, "supplier_id": gupta, "supplier_ref": "G1", "supplier_date": DAY, "interstate": False,
        "lines": [{"item_id": soap["id"], "qty": 10000, "price": 9000, "discount": 0, "gst_bp": 1800}],
        "total": 106200, "payments": [{"method": "bank", "amount": 50000}],
    })
    shop.ok("POST", "/api/purchase-returns", json={
        "id": str(uuid4()), "purchase_id": purchase, "lines": [{"line": 1, "qty": 1000}]})
    shop.ok("POST", f"/api/customers/{meena}/payments", json={"id": str(uuid4()), "method": "cash", "amount": 7000})
    wrong = str(uuid4())
    shop.ok("POST", f"/api/suppliers/{gupta}/payments", json={"id": wrong, "method": "bank", "amount": 9000})
    shop.ok("POST", f"/api/suppliers/{gupta}/payments/{wrong}/cancel")
    code = "123456789012"
    shop.ok("POST", "/api/returns", json={
        "id": str(uuid4()), "bill_id": first["id"], "lines": [{"line": 1, "qty": 2000}],
        "refunds": [{"method": "cash", "amount": 3600}], "credit": {"code": code, "amount": 20000}})
    shop.sell((soap, 2000), paid=[("card", 3600)], credits=[{"code": code, "amount": 20000}])
    points = shop.ok("GET", f"/api/customers/{meena}")["points"]
    shop.sell((rice, 1000), party=meena, paid=[("cash", 5000 - points * 100)], points={"points": points, "amount": points * 100})
    for gift in ("222222222222", "333333333333"):
        shop.ok("POST", "/api/vouchers", json={"id": str(uuid4()), "code": gift, "payment": {"method": "upi", "amount": 50000}})
    shop.ok("POST", "/api/vouchers/333333333333/cancel")
    rent, tea = str(uuid4()), str(uuid4())
    shop.ok("POST", "/api/expenses", json={"id": rent, "method": "bank", "amount": 90000, "category": "Rent"})
    shop.ok("POST", "/api/expenses", json={"id": tea, "method": "cash", "amount": 2000, "category": "Tea"})
    shop.ok("POST", f"/api/expenses/{tea}/cancel")
    shop.ok("POST", "/api/expenses", json={"id": str(uuid4()), "method": "cash", "amount": 1500, "category": "Cash taken by owner"})
    shop.ok("POST", "/api/sale-orders", json={
        "id": str(uuid4()), "kind": "order", "party_id": meena, "lines": [{"item_id": rice["id"], "qty": 1000, "price": 5000}],
        "advance": [{"method": "cash", "amount": 1000}, {"method": "upi", "amount": 500}]})
    return meena, gupta


def test_everything_adds_up(shop, admin):
    meena, gupta = busy_day(shop)
    expected = shop.ok("GET", "/api/closing")["now"]["expected"]
    assert balance(shop, "cash") == expected
    shop.ok("POST", "/api/closing", json={"id": str(uuid4()), "counted": expected - 500, "kept": 1000})
    assert balance(shop, "cash") == 1000
    assert balance(shop, "safe") == expected - 1500
    assert balance(shop, "cash_short") == 500
    shop.ok("POST", "/api/journals", json={"id": str(uuid4()), "day": DAY, "note": "To the bank", "lines": [
        {"account": "bank", "amount": 5000}, {"account": "safe", "amount": -5000}]})

    uneven = admin.execute(
        "SELECT voucher FROM postings GROUP BY voucher HAVING sum(amount) <> 0 "
        "OR sum(amount) FILTER (WHERE account = 'clearing') <> 0").fetchall()
    assert uneven == []
    assert balance(shop, "customers") == shop.balance("customer", meena)
    assert balance(shop, "suppliers") == -shop.balance("supplier", gupta)
    assert balance(shop, "vouchers") == -50000
    assert balance(shop, "expense:Rent") == 90000
    assert balance(shop, "expense:Tea") == 0
    assert balance(shop, "drawings") == 1500

    found = books(shop)
    sheet = found["balance_sheet"]
    assert sum(one["amount"] for one in sheet["assets"]) == sum(one["amount"] for one in sheet["liabilities"])
    # Soap: 15 left at 80, 10 came at 90, 1 of those went back, 2 came back at 80, and 2 were sold
    # at the average. Rice: 10 - 2.
    stock = next(one["amount"] for one in sheet["assets"] if one["name"] == "Stock")
    assert stock == round((15 * 8000 + 9 * 9000 + 2 * 8000) * 24 / 26) + 8 * 4000
    result = found["profit_and_loss"]
    sales = 5 * 10000 + 5000 - 2 * 10000 + 2 * 10000 + 5000
    assert sum(one["amount"] for one in result["sales"]) == sales
    assert result["gross_profit"] == sales - (20 * 8000 + 10 * 4000) - 9 * 9000 + stock


def test_books_of_an_earlier_day_do_not_move(shop):
    busy_day(shop)
    before = str(today() - timedelta(days=1))
    old = shop.ok("GET", f"/api/reports/books?start={before}&end={before}")
    assert all(one["amount"] == 0 for one in old["balance_sheet"]["assets"])


def test_a_bill_without_its_payment_is_shown(shop):
    soap = shop.item("Soap", 10000)
    shop.sell((soap, 1000), paid=[], credits=[{"code": "999999999999", "amount": 10000}])
    assert balance(shop, "clearing") == 10000


def test_composition_shops_have_the_tax_in_the_cost(shop):
    shop.ok("PATCH", "/api/business", json={"gst_scheme": "composition", "gstin": "27ABCDE1234F1Z5"})
    soap, gupta = shop.item("Soap", 11800, 1800), shop.party("supplier", "Gupta")
    shop.ok("POST", "/api/purchases", json={
        "id": str(uuid4()), "supplier_id": gupta, "supplier_ref": "G1", "supplier_date": DAY, "interstate": False,
        "lines": [{"item_id": soap["id"], "qty": 1000, "price": 10000, "gst_bp": 1800}], "total": 11800})
    assert balance(shop, "purchases") == 11800
    assert balance(shop, "in_cgst") == 0
    assert books(shop)["profit_and_loss"]["net_profit"] == 0  # Bought, not sold: it is all stock.


def test_journal_entries(shop):
    van = str(uuid4())
    shop.ok("POST", "/api/accounts", json={"id": van, "name": "Van", "group": "fixed"})
    assert shop.owner.post("/api/accounts", json={"id": str(uuid4()), "name": "sales", "group": "income"}).status_code == 409
    entry = {"id": str(uuid4()), "day": DAY, "note": "Bought a van", "lines": [
        {"account": van, "amount": 500000}, {"account": "cash", "amount": -100000}, {"account": "loans", "amount": -400000}]}
    first = shop.ok("POST", "/api/journals", json=entry)
    assert shop.ok("POST", "/api/journals", json=entry) == first
    assert shop.ok("GET", "/api/closing")["now"]["expected"] == -100000
    seen = shop.ok("GET", f"/api/account-entries?code={van}&{PERIOD}")
    assert (seen["opening"], seen["closing"], seen["entries"][0]["number"]) == (0, 500000, first["number"])
    for lines in (
        [{"account": van, "amount": 5}, {"account": "cash", "amount": -4}],
        [{"account": "sales", "amount": -5}, {"account": "cash", "amount": 5}],
        [{"account": "nothing", "amount": -5}, {"account": "cash", "amount": 5}],
    ):
        assert shop.owner.post("/api/journals", json=entry | {"id": str(uuid4()), "lines": lines}).status_code == 422
    shop.ok("POST", f"/api/journals/{entry['id']}/cancel", json={"id": str(uuid4())})
    assert balance(shop, van) == balance(shop, "cash") == 0
    assert [one["cancelled"] for one in shop.ok("GET", f"/api/journals?{PERIOD}")] == [False, True]


def test_bank_matching(shop):
    busy_day(shop)
    lines = [
        {"day": DAY, "text": "NEFT RENT", "amount": -90000}, {"day": DAY, "text": "CARD SETTLEMENT", "amount": 3500},
        {"day": DAY, "text": "SMS CHARGE", "amount": -100}, {"day": DAY, "text": "SMS CHARGE", "amount": -100},
    ]
    assert shop.ok("POST", "/api/bank/lines", json={"lines": lines}) == {"added": 4, "known": 0}
    assert shop.ok("POST", "/api/bank/lines", json={"lines": lines}) == {"added": 0, "known": 4}
    assert shop.ok("POST", "/api/bank/match") == {"matched": 1, "written": 0}
    now = shop.ok("GET", "/api/bank")
    waiting = {one["text"]: one for one in now["waiting"]}
    assert set(waiting) == {"CARD SETTLEMENT", "SMS CHARGE"}
    # The payment made at the purchase, and a payment with its cancellation.
    assert sorted(one["amount"] for one in now["entries"]) == [-50000, -9000, 9000]
    entry = {"id": str(uuid4()), "lines": [{"account": "card", "amount": -3600}, {"account": "bank_charges", "amount": 100}]}
    path = f"/api/bank/lines/{waiting['CARD SETTLEMENT']['id']}"
    for _ in range(2):
        shop.ok("POST", f"{path}/record", json=entry)
    assert balance(shop, "card") == 0
    assert shop.owner.post(f"/api/journals/{entry['id']}/cancel", json={"id": str(uuid4())}).status_code == 409
    sms = f"/api/bank/lines/{waiting['SMS CHARGE']['id']}/mark"
    payment = next(one["id"] for one in now["entries"] if one["amount"] == -50000)
    assert shop.owner.post(sms, json={"kind": "matched", "entries": [payment]}).status_code == 422
    shop.ok("POST", sms, json={"kind": "ignored"})
    shop.ok("POST", f"{path}/mark", json={"kind": "open"})
    now = shop.ok("GET", "/api/bank")
    assert next(one for one in now["waiting"] if one["amount"] == 3500)["suggestions"] == [entry["id"]]
    assert now["in_books"] == -50000 - 90000 + 3500
    assert now["in_bank"] == -90000 + 3500 - 100


def test_tally_files(shop):
    busy_day(shop)
    shop.party("customer", "Meena")  # A second person with the same name.
    shop.party("supplier", "Rao & Sons <Pune>")
    masters = ET.fromstring(shop.owner.get(f"/api/reports/tally?{PERIOD}&what=masters").text)
    names = [one.get("NAME") for one in masters.iter("LEDGER")]
    assert {"Meena", "Meena (2)", "Rao & Sons <Pune>", "Gupta", "Rent"} <= set(names)
    assert len(names) == len(set(names))
    vouchers = list(ET.fromstring(shop.owner.get(f"/api/reports/tally?{PERIOD}&what=vouchers").text).iter("VOUCHER"))
    assert {one.get("VCHTYPE") for one in vouchers} == {"Sales", "Purchase", "Credit Note", "Debit Note", "Receipt", "Payment", "Journal"}
    for one in vouchers:
        lines = list(one.iter("ALLLEDGERENTRIES.LIST"))
        assert sum(round(float(line.findtext("AMOUNT")) * 100) for line in lines) == 0
        assert {line.findtext("LEDGERNAME") for line in lines} <= set(names)
        for line in lines:
            assert (line.findtext("ISDEEMEDPOSITIVE") == "Yes") == line.findtext("AMOUNT").startswith("-")


def test_gstr1_file(shop):
    shop.regular_gst()
    soap = shop.item("Soap", 11800, 1800, hsn="3401")
    rice = shop.item("Rice", 5000, unit="KG")
    big = shop.item("Fridge", 11800000, 1800, hsn="8418")
    gstin = "27AAAAA0000A1Z5"
    ravi = shop.party("customer", "Ravi", gstin=gstin)
    shop.sell((soap, 2000), (rice, 1000), party=ravi, party_name="Ravi", party_gstin=gstin)
    walk_in = shop.sell((soap, 3000), (rice, 2000))
    far = shop.bill((big, 1000)) | {"place": "29", "interstate": True}
    assert shop.send(far) == ["saved"]
    shop.ok("POST", "/api/returns", json={
        "id": str(uuid4()), "bill_id": walk_in["id"], "lines": [{"line": 1, "qty": 1000}],
        "refunds": [{"method": "cash", "amount": 11800}]})
    shop.ok("POST", "/api/returns", json={
        "id": str(uuid4()), "bill_id": far["id"], "lines": [{"line": 1, "qty": 1000}],
        "refunds": [{"method": "cash", "amount": 11800000}]})
    reply = shop.ok("GET", f"/api/reports/gstr1?{MONTH}")
    file = reply["file"]
    assert file["fp"] == f"{today():%m%Y}"
    [buyer] = file["b2b"]
    assert buyer["ctin"] == gstin
    assert buyer["inv"][0]["val"] == 286
    assert buyer["inv"][0]["itms"] == [{"num": 1, "itm_det": {"rt": 18, "txval": 200, "camt": 18, "samt": 18, "csamt": 0}}]
    assert file["b2cl"][0]["pos"] == "29"
    assert file["b2cl"][0]["inv"][0]["itms"][0]["itm_det"] == {"rt": 18, "txval": 100000, "iamt": 18000, "csamt": 0}
    assert file["b2cs"] == [{"sply_ty": "INTRA", "typ": "OE", "pos": "27", "rt": 18, "txval": 200, "camt": 18, "samt": 18, "csamt": 0}]
    assert file["cdnur"][0]["ntty"] == "C"
    assert {one["sply_ty"]: one["nil_amt"] for one in file["nil"]["inv"]} == {"INTRAB2B": 50, "INTRAB2C": 100}
    assert file["hsn"]["hsn_b2b"][0] | {"num": 1} == {
        "num": 1, "hsn_sc": "3401", "desc": "", "uqc": "PCS", "qty": 2, "rt": 18, "txval": 200, "iamt": 0, "camt": 18, "samt": 18, "csamt": 0}
    assert [one["doc_num"] for one in file["doc_issue"]["doc_det"]] == [1, 5]
    assert "HSN" in reply["problems"][0]
    json.dumps(file)
