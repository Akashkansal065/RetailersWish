"""The working sheet for the yearly GST return."""

from datetime import timedelta
from uuid import uuid4

from app.core import today


def test_the_year_by_its_tables(shop):
    shop.regular_gst()
    soap, milk = shop.item("Soap", 11800, gst=1800), shop.item("Milk", 6000, no_gst="exempt")
    raju = shop.party("customer", "Raju", gstin="27PQRSX1234K1Z5")
    supplier = shop.party("supplier", "Mehta")
    shop.ok("POST", "/api/purchases", json={
        "id": str(uuid4()), "supplier_id": supplier, "supplier_ref": "1", "supplier_date": str(today()), "total": 118000,
        "lines": [{"item_id": soap["id"], "qty": 20000, "price": 5000, "gst_bp": 1800}]})
    shop.sell((soap, 3000), (milk, 2000))
    bill = shop.sell((soap, 5000), party=raju, party_gstin="27PQRSX1234K1Z5")
    shop.ok("POST", "/api/returns", json={
        "id": str(uuid4()), "bill_id": bill["id"], "lines": [{"line": 1, "qty": 1000}], "refunds": [{"method": "cash", "amount": 11800}]})
    year = today().year - (today().month < 4)
    sheet = shop.ok("GET", f"/api/reports/gstr9?year={year}")
    assert [sheet[key]["taxable"] for key in ("to_public", "bills", "credits", "debits", "taxed")] == [30000, 50000, 10000, 0, 70000]
    assert sheet["taxed"]["cgst"] == sheet["taxed"]["sgst"] == 6300
    assert sheet["without"] == {"exempt": 12000, "nil": 0, "outside": 0}
    assert (sheet["turnover"], sheet["may_skip"]) == (82000, True)
    assert sheet["credit"]["goods"] == sheet["credit_left"] == {"taxable": 100000, "cgst": 9000, "sgst": 9000, "igst": 0}
    # The same figures as the worksheet for the month.
    month = shop.ok("GET", f"/api/reports/gstr3b?start={year}-04-01&end={year + 1}-03-31")
    assert month["outward"]["taxable"] == sheet["taxed"]["taxable"] and month["credit"]["other"]["cgst"] == 9000
    assert shop.ok("GET", f"/api/reports/gstr9?year={year - 1}")["turnover"] == 0


def test_only_for_the_regular_scheme(shop):
    assert shop.owner.get("/api/reports/gstr9?year=2026").status_code == 409


def test_the_worksheet_for_a_month_without_a_portal_file(shop):
    shop.regular_gst()
    soap, supplier = shop.item("Soap", 11800, gst=1800), shop.party("supplier", "Mehta")
    shop.ok("POST", "/api/purchases", json={
        "id": str(uuid4()), "supplier_id": supplier, "supplier_ref": "1", "supplier_date": str(today()), "total": 11800,
        "lines": [{"item_id": soap["id"], "qty": 2000, "price": 5000, "gst_bp": 1800}]})
    first = today().replace(day=1)
    last = (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    sheet = shop.ok("GET", f"/api/reports/gstr3b?start={first}&end={last}")
    assert sheet["portal"] is None and sheet["credit"]["other"]["cgst"] == 900
