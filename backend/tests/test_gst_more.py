"""GST: exempt goods, credit that is given back, 2B matching, own invoices, tax taken off, and asking for prices."""

from datetime import datetime, time, timedelta
from uuid import uuid4

import pytest
from test_accounts import balance
from test_gst_match import DAY, GUPTA, MONTH, SHOP, file, found, invoice, trade, upload  # noqa: F401

from app.core import IST, financial_year, today
from app.gstr2b import without_year

MONTH_END = (DAY.replace(day=1) + timedelta(days=32)).replace(day=1) - timedelta(days=1)


def test_the_year_inside_a_number_is_left_out():
    day = DAY.replace(year=2026, month=11)
    same = {without_year(GUPTA, number, day) for number in ("INV/26-27/123", "INV/2026-27/0123", "INV-2627-123", "INV/2026-2027/123", "INV 123")}
    assert len(same) == 1
    assert without_year(GUPTA, "2627", day) != without_year(GUPTA, "", day)
    assert without_year(GUPTA, "INV/25-26/123", day) not in same


def test_bills_are_found_without_the_year_and_under_another_gstin(trade):  # noqa: F811
    year = financial_year(datetime.combine(DAY, time(12), IST))
    trade.buy("123", 1000)
    trade.buy("77", 500)
    other = "29" + GUPTA[2:]
    assert upload(trade, file({GUPTA: [invoice(f"INV/{year[:2]}-{year[2:]}/123", 1000), invoice(f"{year[:2]}-{year[2:]}/123", 900)],
                               other: [invoice("77", 500)]})).is_success
    rows = {row["number"]: (row["state"], row["matched_by"]) for row in found(trade)["rows"]}
    assert rows[f"{year[:2]}-{year[2:]}/123"] == ("differs", "number") or rows[f"INV/{year[:2]}-{year[2:]}/123"][0] in ("matched", "likely")
    assert rows["77"] == ("other_gstin", "pan")


def test_the_worksheet_can_follow_the_portal(trade):  # noqa: F811
    trade.buy("A-1", 1000)
    trade.buy("A-2", 500)
    upload(trade, file({GUPTA: [invoice("A-1", 1000)]}))
    path = f"/api/reports/gstr3b?start={MONTH}&end={MONTH_END}"
    mine, theirs = trade.ok("GET", path), trade.ok("GET", path + "&by_portal=true")
    assert (mine["credit"]["other"]["cgst"], theirs["credit"]["other"]["cgst"]) == (13500, 9000)
    assert (mine["portal"]["claim"]["cgst"], mine["portal"]["missing"]) == (9000, 9000)
    assert trade.ok("GET", f"/api/reports/gstr3b?start={MONTH}&end={DAY}")["portal"] is None


def test_credit_that_is_given_back_is_an_expense(shop):
    shop.regular_gst(SHOP)
    rice, soap = shop.item("Rice", price=30000, no_gst="exempt"), shop.item("Soap", price=11800, gst=1800)
    shop.sell((rice, 1000), (soap, 1000))
    back = {"id": str(uuid4()), "day": f"{today()}", "cgst": 500, "sgst": 500, "note": "Rice"}
    first = today().replace(day=1)
    last = (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    path = f"/api/reports/gstr3b?start={first}&end={last}"
    before = shop.ok("GET", path)
    assert before["share_without_gst"] == 7500
    for _ in range(2):
        shop.ok("POST", "/api/credit-reversals", json=back)
    after = shop.ok("GET", path)
    assert after["given_back"]["cgst"] == 500 and [one["note"] for one in after["reversals"]] == ["Rice"]
    shop.ok("DELETE", f"/api/credit-reversals/{back['id']}")
    assert shop.ok("GET", path)["reversals"] == []


def test_exempt_goods_have_their_own_column(shop):
    shop.regular_gst(SHOP)
    shop.sell((shop.item("Rice", price=30000, no_gst="exempt"), 1000), (shop.item("Salt", price=2000), 1000),
              (shop.item("Diesel", price=9000, no_gst="outside"), 1000))
    made = shop.ok("GET", f"/api/reports/gstr1?start={today()}&end={today()}")
    assert made["file"]["nil"]["inv"] == [{"sply_ty": "INTRAB2C", "nil_amt": 20.0, "expt_amt": 300.0, "ngsup_amt": 90.0}]


def test_the_number_of_hsn_digits_is_checked(shop):
    shop.regular_gst(SHOP)
    shop.ok("PATCH", "/api/business", json={"hsn_digits": 6})
    shop.sell((shop.item("Soap", hsn="3401", gst=1800), 1000), (shop.item("Oil", hsn="15121910", gst=500), 1000))
    problems = " ".join(shop.ok("GET", f"/api/reports/gstr1?start={today()}&end={today()}")["problems"])
    assert "Look at 3401." in problems


def test_an_expense_under_reverse_charge_gets_an_invoice_of_the_shop(shop):
    shop.regular_gst(SHOP)
    tax = {"supplier": "Ram Transport", "bill_number": "12", "bill_day": f"{today()}", "gst_bp": 500, "reverse": True}
    made = [str(uuid4()), str(uuid4())]
    for one in made:
        shop.ok("POST", "/api/expenses", json={"id": one, "method": "cash", "amount": 100000, "category": "Transport", "tax": tax})
    shop.ok("POST", "/api/expenses", json={"id": str(uuid4()), "method": "cash", "amount": 100000, "category": "Transport", "tax": {**tax, "gstin": GUPTA}})
    numbers = sorted(row["own_number"] for row in shop.ok("GET", f"/api/expenses?start={today()}&end={today()}"))
    assert numbers[0] == "" and [one.split("/")[0] for one in numbers[1:]] == ["SI", "SI"]
    shop.ok("POST", f"/api/expenses/{made[0]}/cancel")
    issued = shop.ok("GET", f"/api/reports/gstr1?start={today()}&end={today()}")["file"]["doc_issue"]["doc_det"]
    [own] = [one["docs"][0] for one in issued if one["doc_num"] == 2]
    assert (own["totnum"], own["cancel"], own["net_issue"]) == (2, 1, 1)


@pytest.fixture
def rent(shop):
    kind = {"id": str(uuid4()), "name": "Rent", "rate_bp": 1000, "no_pan_bp": 2000, "one_limit": 5000000, "year_limit": 10000000}
    shop.ok("POST", "/api/tds-kinds", json=kind)
    return kind


def test_income_tax_is_taken_off_once_a_limit_is_passed(shop, rent):
    def ask(amount, pan="ABCDE1234F", payee="Landlord"):
        return shop.ok("POST", "/api/tds-kinds/work-out", json={"kind_id": rent["id"], "payee": payee, "pan": pan, "amount": amount})["tds"]

    def pay(amount, tds, **more):
        one = {"id": str(uuid4()), "method": "bank", "amount": amount, "category": "Rent",
               "tds": {"kind_id": rent["id"], "payee": "Landlord", "pan": "ABCDE1234F", "tds": tds}, **more}
        for _ in range(2):
            shop.ok("POST", "/api/expenses", json=one)
        return one["id"]
    assert ask(4000000) == 0
    assert ask(6000000) == 600000  # one payment above its limit
    assert ask(6000000, pan="") == 1200000
    pay(4000000, 0)
    first = pay(5000000, 0)
    # The year passes its limit now, so the earlier payments count as well.
    assert ask(4000000) == 1300000
    last = pay(4000000, 1300000)
    assert (balance(shop, "expense:Rent"), balance(shop, "tds_due"), balance(shop, "bank")) == (13000000, -1300000, -11700000)
    rows = shop.ok("GET", f"/api/tds?start={today()}&end={today()}")
    assert [(one["pan"], one["paid"], one["tds"]) for one in rows][-1] == ("ABCDE1234F", 4000000, 1300000)
    for one in (first, last):
        shop.ok("POST", f"/api/expenses/{one}/cancel")
    assert (balance(shop, "expense:Rent"), balance(shop, "tds_due"), balance(shop, "bank")) == (4000000, 0, -4000000)
    assert ask(4000000) == 0


def test_income_tax_is_not_taken_off_the_gst(shop, rent):
    shop.regular_gst(SHOP)
    one = {"id": str(uuid4()), "method": "bank", "amount": 11800000, "category": "Rent",
           "tax": {"supplier": "Landlord", "gstin": GUPTA, "bill_number": "1", "bill_day": f"{today()}", "gst_bp": 1800},
           "tds": {"kind_id": rent["id"], "payee": "Landlord", "pan": "ABCDE1234F", "tds": 1000000}}
    shop.ok("POST", "/api/expenses", json=one)
    assert shop.ok("GET", f"/api/tds?start={today()}&end={today()}")[0]["paid"] == 10000000
    assert (balance(shop, "expense:Rent"), balance(shop, "in_cgst"), balance(shop, "bank")) == (10000000, 900000, -10800000)
    assert shop.owner.post("/api/expenses", json={**one, "id": str(uuid4()), "tds": {**one["tds"], "tds": 11800000}}).status_code == 422


def test_an_eway_file_for_goods_to_another_store(shop):
    shop.regular_gst(SHOP)
    here = shop.ok("GET", "/api/stores")[0]["id"]
    made = shop.owner.post("/api/stores", json={"name": "Second"})
    assert made.is_success, made.text
    there = made.json()["id"]
    shop.ok("PATCH", f"/api/stores/{here}", json={"address": "1 MG Road", "city": "Pune", "pincode": "411001"})
    fan = shop.item("Fan", hsn="8414", cost=50000)
    shop.ok("POST", "/api/stock/corrections", headers={"X-Store": here}, json={"id": str(uuid4()), "item_id": fan["id"], "counted": 5000, "reason": "Found"})
    transfer = {"id": str(uuid4()), "to_store": there, "lines": [{"item_id": fan["id"], "qty": 2000}]}
    shop.ok("POST", "/api/transfers", headers={"X-Store": here}, json=transfer)
    trip = {"to_address": "2 FC Road", "to_city": "Pune", "to_pincode": "411001", "km": 0, "vehicle": "MH12AB1234"}
    [bill] = shop.ok("POST", f"/api/transfers/{transfer['id']}/eway-file", json=trip)["billLists"]
    assert (bill["docType"], bill["subSupplyType"], bill["totInvValue"], bill["transDistance"], bill["toGstin"]) == ("CHL", 5, 1000.0, 1, SHOP)


def test_suppliers_are_asked_for_their_price(shop):
    soap, gupta = shop.item("Soap"), shop.party("supplier", "Gupta")
    ask = {"id": str(uuid4()), "lines": [{"item_id": soap["id"], "qty": 12000}]}
    shop.ok("POST", "/api/price-asks", json=ask)
    path = f"/api/price-asks/{ask['id']}"
    assert shop.owner.post(path + "/answers", json={"supplier_id": gupta, "prices": {str(uuid4()): 100}}).status_code == 422
    for price in (900, 800):
        shop.ok("POST", path + "/answers", json={"supplier_id": gupta, "prices": {soap["id"]: price}})
    [found_ask] = shop.ok("GET", "/api/price-asks")
    assert found_ask["answers"] == [{"supplier_id": gupta, "name": "Gupta", "prices": {soap["id"]: 800}}]
    shop.ok("POST", path + "/close")
    assert shop.owner.post(path + "/answers", json={"supplier_id": gupta, "prices": {}}).status_code == 409
