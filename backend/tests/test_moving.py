"""Moving in from Tally, Vyapar, Marg and others."""

import io
from uuid import uuid4

import pytest
from openpyxl import Workbook

from app.core import today
from app.moving import ITEM_NAMES, guess

TALLY = """<ENVELOPE><BODY><IMPORTDATA><REQUESTDATA>
<TALLYMESSAGE xmlns:UDF="TallyUDF"><GROUP NAME="Pune Customers"><PARENT>Sundry Debtors</PARENT></GROUP></TALLYMESSAGE>
<TALLYMESSAGE xmlns:UDF="TallyUDF"><STOCKITEM NAME="Tata Salt 1 kg"><PARENT>Grocery</PARENT><BASEUNITS>Nos</BASEUNITS>
  <OPENINGBALANCE> 24 Nos</OPENINGBALANCE><OPENINGRATE>20.50/Nos</OPENINGRATE><OPENINGVALUE>-492.00</OPENINGVALUE>
  <GSTDETAILS.LIST><HSNCODE>2501</HSNCODE><STATEWISEDETAILS.LIST><RATEDETAILS.LIST><GSTRATEDUTYHEAD>CGST</GSTRATEDUTYHEAD><GSTRATE> 2.50</GSTRATE></RATEDETAILS.LIST>
    <RATEDETAILS.LIST><GSTRATEDUTYHEAD>IGST</GSTRATEDUTYHEAD><GSTRATE> 5</GSTRATE></RATEDETAILS.LIST></STATEWISEDETAILS.LIST></GSTDETAILS.LIST>
  <LANGUAGENAME.LIST><NAME.LIST><NAME>Tata Salt 1 kg</NAME><NAME>8904043901015</NAME></NAME.LIST></LANGUAGENAME.LIST>
  <STANDARDPRICELIST.LIST><DATE>20240401</DATE><RATE>24.00/Nos</RATE></STANDARDPRICELIST.LIST>
  <STANDARDPRICELIST.LIST><DATE>20260401</DATE><RATE>26.00/Nos</RATE></STANDARDPRICELIST.LIST><UDF:X.LIST/></STOCKITEM></TALLYMESSAGE>
<TALLYMESSAGE><STOCKITEM NAME="Crocin 650"><PARENT>&#4; Primary</PARENT><BASEUNITS>Strip</BASEUNITS><OPENINGBALANCE> 15 Strip</OPENINGBALANCE>
  <BATCHALLOCATIONS.LIST><BATCHNAME>B1</BATCHNAME><OPENINGBALANCE> 10 Strip</OPENINGBALANCE><EXPIRYPERIOD>31-Mar-28</EXPIRYPERIOD></BATCHALLOCATIONS.LIST>
  <BATCHALLOCATIONS.LIST><BATCHNAME>B2</BATCHNAME><OPENINGBALANCE> 5 Strip</OPENINGBALANCE><EXPIRYPERIOD>30-Jun-28</EXPIRYPERIOD></BATCHALLOCATIONS.LIST></STOCKITEM></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER NAME="Asha Traders"><PARENT>Pune Customers</PARENT><OPENINGBALANCE>-1500.00</OPENINGBALANCE><LEDGERMOBILE>9820012345</LEDGERMOBILE>
  <PARTYGSTIN>27AAPFU0939F1ZV</PARTYGSTIN><ADDRESS.LIST><ADDRESS>4 Hill Road</ADDRESS><ADDRESS>Pune</ADDRESS></ADDRESS.LIST><BILLCREDITPERIOD>30 Days</BILLCREDITPERIOD></LEDGER></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER NAME="Laxmi Agency"><PARENT>Sundry Creditors</PARENT><OPENINGBALANCE>2500.00</OPENINGBALANCE></LEDGER></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER NAME="HDFC Bank"><PARENT>Bank Accounts</PARENT><OPENINGBALANCE>-90000.00</OPENINGBALANCE></LEDGER></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER NAME="Car loan"><PARENT>Secured Loans</PARENT><OPENINGBALANCE>40000.00</OPENINGBALANCE></LEDGER></TALLYMESSAGE>
</REQUESTDATA></IMPORTDATA></BODY></ENVELOPE>"""


def bring(shop, what, data, **more):
    return shop.ok("POST", "/api/move-in", params={"what": what, **more}, content=data)


def excel(*rows):
    book, out = Workbook(), io.BytesIO()
    for row in rows:
        book.active.append(row)
    book.save(out)
    return out.getvalue()


@pytest.mark.parametrize("coding", ["utf-8", "utf-16"])
def test_everything_from_one_tally_file(shop, coding):
    data = TALLY.encode(coding)
    checked = bring(shop, "items", data)
    assert (checked["new"], checked["errors"], checked["asks"], checked["saved"], checked["columns"]) == (2, [], 2, False, None)
    assert bring(shop, "items", data, save=True)["saved"]
    items = {one["name"]: one for one in shop.ok("GET", "/api/items")}
    salt, crocin = items["Tata Salt 1 kg"], items["Crocin 650"]
    assert (salt["price"], salt["cost"], salt["hsn"], salt["gst_bp"], salt["stock"], salt["barcode"], salt["unit"], salt["category"]) == (
        2600, 2050, "2501", 500, 24000, "8904043901015", "PCS", "Grocery")
    assert crocin["ask_price"] and crocin["stock"] == 15000 and crocin["category"] == "" and crocin["unit"] == "STRIP"
    assert {(one["number"], one["expires"]) for one in shop.ok("GET", "/api/batches")} == {("B1", "2028-03-31"), ("B2", "2028-06-30")}
    assert bring(shop, "customers", data, save=True)["opening"] == 150000
    [asha] = shop.ok("GET", "/api/customers")
    assert (asha["name"], asha["phone"], asha["gstin"], asha["credit_days"], asha["balance"]) == ("Asha Traders", "9820012345", "27AAPFU0939F1ZV", 30, 150000)
    bring(shop, "suppliers", data, save=True)
    assert [(one["name"], one["balance"]) for one in shop.ok("GET", "/api/suppliers")] == [("Laxmi Agency", 250000)]
    others = shop.ok("POST", "/api/move-in/accounts", content=data)
    assert [(one["name"], one["amount"], one["account"]) for one in others] == [("HDFC Bank", 9_000_000, "bank"), ("Car loan", -4_000_000, "loans")]
    shop.ok("POST", "/api/journals", json={"id": str(uuid4()), "day": str(today()), "note": "Balances from Tally", "lines": [
        *({"account": one["account"], "amount": one["amount"]} for one in others), {"account": "opening", "amount": -5_000_000}]})


def test_a_list_from_vyapar_with_prices_before_tax(shop):
    data = excel(["Item name*", "Item code", "HSN", "Sale price", "Purchase price", "Current stock quantity", "Minimum stock quantity", "Tax Rate", "Inclusive Of Tax", "Base Unit (x)"],
                 ["Soap", 8901030865278, 3401, 50, 40, 12, 5, "GST@18%", "Exclusive", "PIECES"],
                 ["Rice", None, 402, 60, 50, -3, None, "Exempt", "Inclusive", "KILOGRAMS"],
                 ["Tea", None, None, None, None, None, None, None, None, None])
    found = bring(shop, "items", data)
    assert [one["field"] for one in found["columns"]] == ["name", "barcode", "hsn", "price", "cost", "opening", "low_stock", "gst_bp", "inclusive", "unit"]
    assert found["columns"][0]["examples"] == ["Soap", "Rice", "Tea"] and found["asks"] == 1
    bring(shop, "items", data, save=True)
    items = {one["name"]: one for one in shop.ok("GET", "/api/items")}
    assert (items["Soap"]["price"], items["Soap"]["barcode"], items["Soap"]["stock"], items["Soap"]["unit"]) == (5900, "8901030865278", 12000, "PCS")
    assert (items["Rice"]["price"], items["Rice"]["hsn"], items["Rice"]["stock"], items["Rice"]["unit"], items["Rice"]["gst_bp"]) == (6000, "0402", 0, "KGS", 0)


def test_a_marg_report_with_a_heading_and_strips(shop):
    shop.ok("PATCH", "/api/business", json={"medical": True})
    data = excel(["ASHA MEDICAL STORE"], ["STOCK STATEMENT AS ON 25/12/2026"],
                 ["Product Name", "Packing", "Company", "Batch No.", "Exp.Dt.", "M.R.P.", "Rate-A", "P.Rate", "Cl. Stock", "GST%"],
                 ["DOLO 650", "15'S", "MICRO", "D100", "03/28", 30.9, 26.5, 22, 10, 5],
                 ["DOLO 650", "15'S", "MICRO", "D200", "06/28", 30.9, 26.5, 22, 4, 5],
                 ["CORES SYRUP", "100ML", "PFIZER", "C1", "wrong", 120, 100, 80, 3, 5])
    found = bring(shop, "items", data)
    assert found["errors"] == [{"row": 6, "problem": "'wrong' is not an expiry date, such as 03/27"}]
    assert not bring(shop, "items", data, save=True)["saved"]
    # A medicine is sold at its MRP, so the person chooses that column, and leaves the wrong row for later.
    columns = "name,pack,brand,batch,expires,price,,cost,opening,gst_bp"
    assert bring(shop, "items", data, save=True, leave_out=True, columns=columns)["new"] == 1
    [dolo] = shop.ok("GET", "/api/items")
    assert (dolo["price"], dolo["pack"], dolo["stock"], dolo["brand"], dolo["tracks_batches"]) == (3090, 15, 14000, "MICRO", True)
    assert shop.owner.post("/api/move-in", params={"what": "items", "columns": "name,name,,,,,,,,"}, content=data).status_code == 422


def test_what_people_owe_on_either_side(shop):
    data = b"Party Name,Mobile,Balance,Dr/Cr\nAsha,98200 12345,\"1,500.00\",Dr\nRavi,98200 12346,200,Cr\nMeena,98200 12347,0,Dr\n"
    bring(shop, "customers", data, save=True)
    assert {one["name"]: one["balance"] for one in shop.ok("GET", "/api/customers")} == {"Asha": 150000, "Ravi": -20000, "Meena": 0}
    bring(shop, "suppliers", b"Name,Closing Balance\nLaxmi,900.50 Cr\nGanesh,100 Dr\n", save=True)
    assert {one["name"]: one["balance"] for one in shop.ok("GET", "/api/suppliers")} == {"Laxmi": 90050, "Ganesh": -10000}


def test_what_is_no_list_at_all(shop):
    for data in (b"", b"<html><body>no</body></html>", b"<!DOCTYPE x [<!ENTITY a 'b'>]><ENVELOPE><LEDGER>&a;</LEDGER></ENVELOPE>", b"PK nonsense"):
        assert shop.owner.post("/api/move-in", params={"what": "items"}, content=data).status_code == 422, data
    found = bring(shop, "items", b"Foo,Bar\n1,2\n")
    assert found["errors"][0]["problem"] == "Say which column has the name"


def test_each_part_needs_its_own_permission(shop):
    shop.new_role("Buyer", "suppliers.list.edit")
    shop.add("ravi", "Buyer")
    ravi = shop.sign_in("ravi")
    data = b"Name,Phone\nLaxmi,9820012345\n"
    assert ravi.post("/api/move-in", params={"what": "customers"}, content=data).status_code == 403
    assert ravi.post("/api/move-in", params={"what": "suppliers", "save": True}, content=data).json()["saved"]


def test_guessing():
    assert guess(["Sr No", "ITEM NAME", "Rate", "S.Rate", "MRP"], ITEM_NAMES) == ["", "name", "", "price", "mrp"]
