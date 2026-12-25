"""The owner's figures, slow stock, supplier prices and the GST worksheets."""

from datetime import date
from uuid import uuid4

import pytest

from app.core import today
from app.insights import month_before, settle, year_before


def period():
    return f"start={today()}&end={today()}"


def buy(shop, item, supplier, price, qty=10000, ref=None, **more):
    total = price * qty // 1000
    total += total * item["gst_bp"] // 10000
    shop.ok("POST", "/api/purchases", json={
        "id": str(uuid4()), "supplier_id": supplier, "supplier_ref": ref or uuid4().hex[:8], "supplier_date": str(today()),
        "lines": [{"item_id": item["id"], "qty": qty, "price": price, "gst_bp": item["gst_bp"], **more}], "total": total})


def test_dates():
    assert month_before(date(2027, 3, 31)) == date(2027, 2, 28)
    assert year_before(date(2028, 2, 29)) == date(2027, 2, 28)


def test_trend(shop):
    shop.sell((shop.item("Soap", 5000), 2000))
    found = shop.ok("GET", "/api/reports/trend")
    assert (len(found["days"]), len(found["months"])) == (30, 12)
    assert found["days"][-1]["total"] == found["months"][-1]["total"] == found["this_month"] == 10000
    assert found["best"] == [{"label": "Soap", "total": 10000}]


def test_slow_stock(shop, admin):
    soap, tea = shop.item("Soap"), shop.item("Tea")
    supplier = shop.party("supplier", "Mehta")
    buy(shop, soap, supplier, 5000)
    buy(shop, tea, supplier, 5000)
    assert shop.ok("GET", "/api/reports/slow-stock?days=30") == []
    with admin.transaction():
        admin.execute("SELECT set_config('app.forgetting', 'on', true)")
        admin.execute("ALTER TABLE stock_moves DISABLE TRIGGER USER")
        admin.execute("UPDATE stock_moves SET at = at - interval '50 days' WHERE item_id = ANY(%s::uuid[])", ([soap["id"], tea["id"]],))
        admin.execute("ALTER TABLE stock_moves ENABLE TRIGGER USER")
    shop.sell((tea, 1000))
    assert [(r["name"], r["value"]) for r in shop.ok("GET", "/api/reports/slow-stock?days=30")] == [("Soap", 50000)]


def test_supplier_prices(shop):
    soap = shop.item("Soap", 10000)
    mehta, gupta = shop.party("supplier", "Mehta"), shop.party("supplier", "Gupta")
    buy(shop, soap, mehta, 5000)
    buy(shop, soap, gupta, 5500, free=1000)  # Eleven for the price of ten.
    row, = shop.ok("GET", "/api/reports/supplier-prices")
    assert [(s["supplier"], s["price"]) for s in row["suppliers"]] == [("Gupta", 5000), ("Mehta", 5000)]
    assert len(shop.ok("GET", f"/api/reports/supplier-prices?item_id={soap['id']}")) == 2


def test_gstr3b(shop):
    shop.regular_gst()
    soap = shop.item("Soap", 11800, 1800)
    buy(shop, soap, shop.party("supplier", "Mehta", gstin="27ABCDE1234F1Z5"), 5000)
    shop.sell((soap, 10000))
    found = shop.ok("GET", f"/api/reports/gstr3b?{period()}")
    assert found["outward"] == {"taxable": 100000, "cgst": 9000, "sgst": 9000, "igst": 0}
    assert found["credit"]["other"]["cgst"] == 4500
    assert found["to_pay"]["cash"] == {"cgst": 4500, "sgst": 4500, "igst": 0}
    assert shop.owner.get(f"/api/reports/cmp08?{period()}").status_code == 409


@pytest.mark.parametrize(("out", "credit", "cash", "left"), [
    ((0, 0, 100), (30, 30, 20), (0, 0, 20), (0, 0, 0)),
    ((50, 50, 0), (100, 0, 0), (0, 50, 0), (50, 0, 0)),   # CGST never pays SGST.
    ((50, 50, 10), (0, 0, 80), (0, 30, 0), (0, 0, 0)),
])
def test_credit_goes_in_the_order_of_the_law(out, credit, cash, left):
    row = lambda values: dict(zip(("cgst", "sgst", "igst"), values, strict=True))
    assert settle(row(out), row((0, 0, 0)), row(credit)) == {"cash": row(cash), "credit_left": row(left)}


def test_cmp08(shop):
    shop.ok("PATCH", "/api/business", json={"gst_scheme": "composition", "gstin": "27ABCDE1234F1Z5"})
    shop.sell((shop.item("Soap", 100000), 1000))
    found = shop.ok("GET", f"/api/reports/cmp08?{period()}")
    assert (found["sales"], found["cgst"], found["to_pay"]) == (100000, 500, 1000)
    bill = shop.bill((shop.item("Oil", 60000, 500), 1000))
    bill["lines"][0]["gst_bp"] = 0
    shop.send(bill)
    found = shop.ok("GET", f"/api/reports/cmp08?{period()}&without_exempt=true")
    assert (found["sales"], found["taxed"], found["cgst"]) == (160000, 60000, 300)
