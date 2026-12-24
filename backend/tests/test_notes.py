"""Credit and debit notes without goods, store credit, replacement and gift vouchers."""

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from psycopg.errors import RaiseException

from app import notes

YEAR = "start=2026-04-01&end=2027-03-31"


def note(original, change, *lines, payments=(), credit=None, side="bill", **more):
    return {
        "id": str(uuid4()), "original_id": original["id"], "change": change,
        "lines": [{"line": n, "amount": a} for n, a in lines],
        "payments": [{"method": m, "amount": a} for m, a in payments], "note": "Wrong price",
        **({"credit": credit} if credit else {}), **more,
    }


def give_back(bill, *lines, cash=0, credit=None):
    return {
        "id": str(uuid4()), "bill_id": bill["id"],
        "lines": [{"line": n, "qty": q} for n, q in lines],
        "refunds": [{"method": "cash", "amount": cash}] if cash else [],
        **({"credit": credit} if credit else {}),
    }


def code(number=1):
    return f"{number:012d}"


@pytest.fixture
def taxed(shop):
    shop.regular_gst()
    shop.soap = shop.item("Soap", price=11800, gst=1800, cost=7000, opening=10000)
    return shop


def test_credit_note_lowers_the_bill_without_moving_stock(taxed):
    kiran = taxed.party("customer", "Kiran", gstin="27ABCDE1234F1Z5")
    bill = taxed.sell((taxed.soap, 2000), party=kiran, paid=[], party_gstin="27ABCDE1234F1Z5")
    less = taxed.ok("POST", "/api/bill-notes", json=note(bill, "less", (1, 2360)))
    assert less["number"].startswith("CN/") and less["total"] == 2360
    assert taxed.stock()["Soap"] == 8000
    assert taxed.balance("customer", kiran) == 23600 - 2360
    saved = taxed.ok("GET", f"/api/returns/{less['id']}")
    assert (saved["taxable"], saved["cgst"], saved["sgst"]) == (2000, 180, 180)
    # What is left of the bill can still come back, and it all adds up to nothing.
    back = taxed.ok("POST", "/api/returns", json=give_back(bill, (1, 1000)))
    assert back["total"] == 10620 or back["total"] == 10600
    last = taxed.ok("POST", "/api/returns", json=give_back(bill, (1, 1000)))
    assert less["total"] + back["total"] + last["total"] == bill["total"]
    assert taxed.balance("customer", kiran) == 0
    report = taxed.ok("GET", f"/api/reports/gst?{YEAR}")
    assert sum(row["taxable"] for row in report["hsn"]) == 0
    assert [row["original_number"] for row in report["b2b_returns"]] == [bill["number"]] * 3
    credit_notes = next(row for row in report["documents"] if row["series"] == "CN")
    assert (credit_notes["count"], credit_notes["missing"]) == (3, 0)


def test_debit_note_raises_the_bill(taxed):
    kiran = taxed.party("customer", "Kiran")
    bill = taxed.sell((taxed.soap, 1000), party=kiran, paid=[])
    more = taxed.ok("POST", "/api/bill-notes",
                    json=note(bill, "more", (1, 1180), payments=[("cash", 180)]))
    assert more["number"].startswith("SD/")
    assert taxed.balance("customer", kiran) == 11800 + 1000
    # Returning everything now also gives back the extra.
    assert taxed.ok("POST", "/api/returns", json=give_back(bill, (1, 1000)))["total"] == 12980
    today = taxed.ok("GET", "/api/reports/today")
    assert (today["bills"], today["sales"], today["returns"]) == (1, 12980, 12980)


def test_a_note_cannot_take_more_than_is_left(taxed):
    bill = taxed.sell((taxed.soap, 1000))
    refused = taxed.owner.post("/api/bill-notes", json=note(bill, "less", (1, 11801), payments=[("cash", 11801)]))
    assert refused.status_code == 409
    unpaid = taxed.owner.post("/api/bill-notes", json=note(bill, "less", (1, 1000)))
    assert unpaid.status_code == 422  # Nobody's dues to take it off.
    all_of_it = note(bill, "less", (1, 11800), payments=[("cash", 11800)])
    first = taxed.ok("POST", "/api/bill-notes", json=all_of_it)
    assert taxed.ok("POST", "/api/bill-notes", json=all_of_it) == first
    assert taxed.owner.post("/api/returns", json=give_back(bill, (1, 1000))).json()["total"] == 0


def test_supplier_notes_change_what_the_shop_owes(taxed):
    hul = taxed.party("supplier", "HUL")
    bought = taxed.ok("POST", "/api/purchases", json={
        "id": str(uuid4()), "supplier_id": hul, "supplier_ref": "A-1", "supplier_date": "2026-12-01",
        "total": 82600,
        "lines": [{"item_id": taxed.soap["id"], "qty": 10000, "price": 7000, "gst_bp": 1800}]})
    less = taxed.ok("POST", "/api/purchase-notes", json=note(bought, "less", (1, 5000)))
    assert less["number"].startswith("DN/") and less["total"] == 5900
    assert taxed.balance("supplier", hul) == 82600 - 5900
    more = taxed.ok("POST", "/api/purchase-notes", json=note(bought, "more", (1, 1000)))
    assert more["number"].startswith("PD/")
    assert taxed.balance("supplier", hul) == 82600 - 5900 + 1180
    listed = taxed.ok("GET", f"/api/purchases?{YEAR}")
    assert {row["kind"] for row in listed} == {"purchase", "purchase_credit", "purchase_debit"}
    report = taxed.ok("GET", f"/api/reports/gst?{YEAR}")
    assert report["purchases"][0]["taxable"] == 70000 - 5000 + 1000
    assert taxed.owner.post("/api/bill-notes", json=note(bought, "less", (1, 1))).status_code == 404


def test_a_late_credit_note_does_not_lower_gst(taxed, monkeypatch):
    bill = taxed.sell((taxed.soap, 1000))
    monkeypatch.setattr(notes, "today", lambda: date(2027, 12, 1))
    late = taxed.ok("POST", "/api/bill-notes",
                    json=note(bill, "less", (1, 1180), payments=[("cash", 1180)]))
    assert taxed.ok("GET", f"/api/returns/{late['id']}")["flags"]
    report = taxed.ok("GET", f"/api/reports/gst?{YEAR}")
    assert sum(row["taxable"] for row in report["hsn"]) == 10000
    assert report["late"] == {"count": 1, "total": 1180}


def test_gst_cut_off_day():
    assert notes.cut_off(datetime(2026, 12, 24, tzinfo=UTC)) == date(2027, 11, 30)
    assert notes.cut_off(datetime(2027, 3, 31, 18, 29, tzinfo=UTC)) == date(2027, 11, 30)
    assert notes.cut_off(datetime(2027, 3, 31, 18, 30, tzinfo=UTC)) == date(2028, 11, 30)


def test_replacement_the_customer_pays_only_the_difference(shop):
    shirt, bigger = shop.item("Shirt M", 50000, opening=5000), shop.item("Shirt L", 60000, opening=5000)
    old = shop.sell((shirt, 1000))
    found = shop.ok("GET", f"/api/returns/bill?number={old['number'].lower()}")
    assert found["id"] == old["id"]
    credit = {"code": code(), "amount": 50000}
    shop.ok("POST", "/api/returns", json=give_back(old, (1, 1000), credit=credit))
    assert shop.ok("GET", f"/api/vouchers/{code()}")["balance"] == 50000
    new = shop.sell((bigger, 1000), paid=[("cash", 10000)], credits=[credit])
    assert shop.stock() == {"Shirt M": 5000, "Shirt L": 4000}
    assert shop.owner.get(f"/api/vouchers/{code()}").status_code == 409  # used up
    saved = shop.ok("GET", f"/api/bills/{new['id']}")
    assert saved["flags"] == []
    assert [(p["method"], p["amount"]) for p in saved["payments"]] == [("cash", 10000), ("credit", 50000)]
    assert shop.ok("GET", "/api/closing")["now"]["expected"] == 60000
    by_payment = shop.ok("GET", f"/api/reports/sales?{YEAR}&by=payment")
    assert {row["label"]: row["total"] for row in by_payment} == {"cash": 60000, "credit": 0}


def test_store_credit_used_twice_is_saved_and_flagged(shop):
    soap = shop.item("Soap", 10000)
    old = shop.sell((soap, 1000))
    credit = {"code": code(), "amount": 10000}
    shop.ok("POST", "/api/returns", json=give_back(old, (1, 1000), credit=credit))
    first, second = (shop.sell((soap, 1000), paid=[], credits=[credit]) for _ in range(2))
    assert shop.ok("GET", f"/api/bills/{first['id']}")["flags"] == []
    assert "already used" in shop.ok("GET", f"/api/bills/{second['id']}")["flags"][0]
    unknown = shop.sell((soap, 1000), paid=[], credits=[{"code": code(9), "amount": 10000}])
    assert "does not exist" in shop.ok("GET", f"/api/bills/{unknown['id']}")["flags"][0]
    twice = shop.bill((soap, 2000), paid=[], credits=[credit, credit])
    assert shop.send(twice) == ["the same store credit is used twice"]


def test_store_credit_can_expire(shop):
    soap = shop.item("Soap", 10000)
    shop.ok("PATCH", "/api/business", json={"credit_days": 30})
    old = shop.sell((soap, 1000))
    shop.ok("POST", "/api/returns", json=give_back(old, (1, 1000), credit={"code": code(), "amount": 10000}))
    listed = shop.ok("GET", "/api/vouchers")[0]
    assert (date.fromisoformat(listed["expires"]) - datetime.now(UTC).date()).days in (30, 31)
    assert listed["number"].startswith("CN/")


def test_gift_voucher_is_sold_spent_and_cancelled(shop):
    soap = shop.item("Soap", 10000)
    sale = {"id": str(uuid4()), "code": code(), "payment": {"method": "cash", "amount": 50000}}
    shop.ok("POST", "/api/vouchers", json=sale)
    shop.ok("POST", "/api/vouchers", json=sale)  # a second click
    assert shop.ok("GET", "/api/closing")["now"]["expected"] == 50000
    assert shop.owner.post("/api/vouchers", json=sale | {"id": str(uuid4())}).status_code == 409
    shop.sell((soap, 1000), paid=[], credits=[{"code": code(), "amount": 10000}])
    assert shop.ok("GET", f"/api/vouchers/{code()}")["balance"] == 40000
    assert shop.owner.post(f"/api/vouchers/{code()}/cancel").status_code == 409
    other = sale | {"id": str(uuid4()), "code": code(2)}
    shop.ok("POST", "/api/vouchers", json=other)
    shop.ok("POST", f"/api/vouchers/{code(2)}/cancel")
    assert shop.ok("GET", "/api/closing")["now"]["expected"] == 50000
    assert shop.ok("GET", "/api/reports/today")["sales"] == 10000  # A voucher is not a sale.


def test_a_cashier_cannot_make_notes_or_vouchers(shop, other_shop, admin):
    soap = shop.item("Soap", 10000)
    bill = shop.sell((soap, 1000))
    shop.add("ravi")
    ravi = shop.sign_in("ravi")
    assert ravi.post("/api/bill-notes", json=note(bill, "less", (1, 100))).status_code == 403
    assert ravi.get("/api/vouchers").status_code == 403
    assert other_shop.owner.post("/api/bill-notes", json=note(bill, "less", (1, 100))).status_code == 404
    assert other_shop.owner.get(f"/api/returns/bill?number={bill['number']}").status_code == 404
    with pytest.raises(RaiseException, match="cannot be edited"):
        admin.execute("DELETE FROM voucher_entries")
