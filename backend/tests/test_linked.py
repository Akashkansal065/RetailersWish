"""Orders from an account link, a supplier and a shop that both use the app, and bills from a file."""

import io
from uuid import uuid4

import pytest
from openpyxl import Workbook

from app.bill_files import bill_of, day_of
from app.core import today


@pytest.fixture
def pair(shop, other_shop):
    """A distributor, and a shop that buys from it and is connected to it."""
    seller, buyer = shop, other_shop
    seller.regular_gst("27ABCDE1234F1Z5")
    buyer.regular_gst("27PQRSX1234K1Z5")
    seller.account = seller.party("customer", "Raju Kirana", gstin="27PQRSX1234K1Z5", wholesale=True, phone="9876543210", credit_limit=None)
    buyer.supplier = buyer.party("supplier", "Mehta Agencies", gstin="27ABCDE1234F1Z5")
    seller.token = seller.ok("POST", f"/api/customers/{seller.account}/statement-link")["token"]
    seller.ok("PATCH", "/api/business", json={"link_orders": True})
    link = f"https://retailerswish.example/#/statement/{seller.token}"
    assert buyer.ok("POST", f"/api/suppliers/{buyer.supplier}/link", json={"link": link}) == {"name": "Test Shop"}
    return seller, buyer


def orders_at(shop):
    return shop.ok("GET", f"/api/online-orders?start={today()}&end={today()}")


def test_a_customer_orders_from_the_account_link(shop):
    soap = shop.item("Soap", 5000, wholesale_price=4000, wholesale_qty=12000, scheme_buy=10, scheme_free=1)
    shop.item("Clonazepam", 9000, schedule="H1")
    meena = shop.party("customer", "Meena Stores", phone="9876500000")
    token = shop.ok("POST", f"/api/customers/{meena}/statement-link")["token"]
    path = f"/api/statement-link/{token}"
    assert shop.owner.get(f"{path}/goods").status_code == 404  # The shop has not allowed it.
    shop.ok("PATCH", "/api/business", json={"link_orders": True})
    found = shop.ok("GET", f"{path}/goods")
    assert [one["name"] for one in found["items"]] == ["Soap"]  # Not a medicine on a prescription.
    assert (found["items"][0]["price"], found["items"][0]["from"]) == (5000, {"qty": 12000, "price": 4000})
    assert "cost" not in str(found)
    order = {"id": str(uuid4()), "note": "Before noon", "lines": [{"item_id": soap["id"], "qty": 20000}]}
    for _ in range(2):  # Sent twice, taken once.
        assert shop.ok("POST", f"{path}/orders", json=order) == {"total": 80000}
    waiting = orders_at(shop)
    assert [(one["name"], one["party_id"], one["lines"][0]["price"], one["lines"][0]["free"]) for one in waiting] == [("Meena Stores", meena, 4000, 2000)]
    made = shop.ok("POST", f"/api/online-orders/{order['id']}/sale-order")
    whole = shop.ok("GET", f"/api/sale-orders/{made['id']}")
    assert (whole["party_id"], whole["total"], whole["lines"][0]["free"], whole["note"]) == (meena, 80000, 2000, "Before noon")
    assert shop.owner.post(f"/api/online-orders/{order['id']}/sale-order").status_code == 409
    assert [one["state"] for one in shop.ok("GET", f"{path}/goods")["orders"]] == ["taken"]
    assert shop.owner.get("/api/statement-link/wrong/goods").status_code == 404


def test_a_bill_goes_from_the_supplier_to_the_shop(pair):
    seller, buyer = pair
    theirs = seller.item("Parle-G 100 g", 1050, gst=500, barcode="8901719101038", mrp=1200)
    mine = buyer.item("Parle G biscuit small", 1200, gst=500, barcode="8901719101038")
    bill = seller.sell((theirs, 7000), paid=[], party=seller.account, party_gstin="27PQRSX1234K1Z5")
    other = seller.party("customer", "Somebody else")
    hidden = seller.sell((theirs, 1000), paid=[], party=other)
    listed = buyer.ok("GET", f"/api/suppliers/{buyer.supplier}/bills")
    assert [(one["number"], one["total"], one["entered"]) for one in listed["bills"]] == [(bill["number"], bill["total"], False)]
    assert buyer.owner.get(f"/api/suppliers/{buyer.supplier}/bills/{hidden['id']}").status_code == 404
    read = buyer.ok("GET", f"/api/suppliers/{buyer.supplier}/bills/{bill['id']}")
    line = read["lines"][0]
    assert (read["supplier"]["id"], read["number"], read["total"]) == (buyer.supplier, bill["number"], bill["total"])
    assert (line["item_id"], line["qty"], line["gst_bp"], line["mrp"], line["their_item"]) == (mine["id"], 7000, 500, 1200, theirs["id"])
    # 7 at 10.50 with 5% GST is 70.00 before it, to the paisa.
    assert round(line["price"] * line["qty"] / 1000) - (line["discount"] or 0) == 7000
    buyer.ok("POST", "/api/purchases", json={
        "id": str(uuid4()), "supplier_id": buyer.supplier, "supplier_ref": read["number"], "supplier_date": read["day"], "total": read["total"],
        "lines": [{"item_id": mine["id"], "qty": 7000, "price": line["price"], "discount": line["discount"] or 0, "gst_bp": 500,
                   "called": line["name"], "their_item": line["their_item"]}]})
    assert buyer.stock()["Parle G biscuit small"] == 7000
    assert buyer.ok("GET", f"/api/suppliers/{buyer.supplier}/bills")["bills"][0]["entered"]
    # Still the seller's session for nothing else: the buyer sees only its own shop afterwards.
    assert [one["name"] for one in buyer.ok("GET", "/api/items")] == ["Parle G biscuit small"]


def test_an_order_goes_from_the_shop_to_the_supplier(pair):
    seller, buyer = pair
    soap = seller.item("Lux Soap 100g", 3000, wholesale_price=2500)
    oil = buyer.item("Mustard oil", 15000)
    lux = buyer.item("LUX soap 100 G", 3500)
    order = str(uuid4())
    buyer.ok("POST", "/api/orders", json={"id": order, "supplier_id": buyer.supplier, "note": "Urgent", "lines": [
        {"item_id": lux["id"], "qty": 24000}, {"item_id": oil["id"], "qty": 5000}]})
    assert buyer.ok("GET", f"/api/orders/{order}/sent") == {"linked": True, "state": None, "total": None}
    for _ in range(2):
        assert buyer.ok("POST", f"/api/orders/{order}/send") == {"total": 60000, "missing": ["Mustard oil"]}
    came = orders_at(seller)
    number = next(one["number"] for one in buyer.ok("GET", f"/api/orders?start={today()}&end={today()}"))
    assert [(one["party_id"], one["party_ref"], one["lines"][0]["item_id"]) for one in came] == [(seller.account, number, soap["id"])]
    assert came[0]["note"] == "Urgent Also wanted: Mustard oil × 5 PCS"
    seller.ok("POST", f"/api/online-orders/{order}/end", json={"kind": "taken"})
    seller.ok("POST", f"/api/online-orders/{order}/steps", json={"state": "packed"})
    assert buyer.ok("GET", f"/api/orders/{order}/sent") == {"linked": True, "state": "packed", "total": 60000}
    seller.ok("PATCH", "/api/business", json={"link_orders": False})
    second = str(uuid4())
    buyer.ok("POST", "/api/orders", json={"id": second, "supplier_id": buyer.supplier, "lines": [{"item_id": lux["id"], "qty": 1000}]})
    assert "does not take orders" in buyer.owner.post(f"/api/orders/{second}/send").text


def test_only_the_right_two_shops_are_connected(pair, admin):
    seller, buyer = pair
    link = {"link": seller.token}
    stranger = buyer.party("supplier", "Another", gstin="27AAAPL1234C1ZV")
    assert "GSTIN is not that of Another" in buyer.owner.post(f"/api/suppliers/{stranger}/link", json=link).text
    assert buyer.owner.post(f"/api/suppliers/{buyer.supplier}/link", json={"link": "nonsense"}).status_code == 422
    own = seller.party("supplier", "Ourselves", gstin=None)
    assert "your own shop" in seller.owner.post(f"/api/suppliers/{own}/link", json=link).text
    # A link in use outlives its year. One that nobody uses does not.
    admin.execute("ALTER TABLE statement_links DISABLE TRIGGER USER")
    admin.execute("UPDATE statement_links SET at = now() - interval '2 years' WHERE token = %s", (seller.token,))
    admin.execute("ALTER TABLE statement_links ENABLE TRIGGER USER")
    assert buyer.ok("GET", f"/api/suppliers/{buyer.supplier}/bills")["linked"]
    buyer.ok("DELETE", f"/api/suppliers/{buyer.supplier}/link")
    assert buyer.ok("GET", f"/api/suppliers/{buyer.supplier}/bills") == {"linked": False, "name": "", "bills": []}
    assert seller.owner.get(f"/api/statement-link/{seller.token}").status_code == 404


def excel(*rows):
    book, out = Workbook(), io.BytesIO()
    for row in rows:
        book.active.append(row)
    book.save(out)
    return out.getvalue()


def test_a_supplier_bill_from_a_file(shop):
    shop.regular_gst()
    supplier = shop.party("supplier", "Mehta Agencies", gstin="27ABCDE1234F1Z5")
    soap, tea = shop.item("Lux Soap", 3500, gst=1800), shop.item("Our own name for tea", 9000, gst=500)
    file = excel(
        ["Invoice No:", "MA/77", None, "Date: 05/12/2026"], ["GSTIN", "27ABCDE1234F1Z5"], [],
        ["Sr", "Item Name", "HSN Code", "Batch No", "Exp", "Qty", "Free", "Rate", "Disc %", "GST%", "MRP"],
        [1, "LUX SOAP", 34011190, "B1", "03/28", 10, 1, 30, 10, 0.18, 40], [2, "Tata Tea 250", 902, None, None, 4, None, 80, None, 5, 95],
        [None, "Total", None, None, None, 14, None, None, None, None, None])
    read = shop.ok("POST", "/api/purchases/file", content=file)
    assert (read["supplier"]["id"], read["number"], read["day"]) == (supplier, "MA/77", "2026-12-05")
    first, second = read["lines"]
    assert (first["item_id"], first["qty"], first["free"], first["price"], first["discount"], first["gst_bp"], first["batch"], first["expires"]) == (
        soap["id"], 10000, 1000, 3000, 3000, 1800, "B1", "2028-03-31")
    assert second["item_id"] is None and "Sr" in read["unsure"][-1]
    # Once a person has said which item this is, the next bill knows it.
    shop.ok("POST", "/api/purchases", json={
        "id": str(uuid4()), "supplier_id": supplier, "supplier_ref": "MA/77", "supplier_date": "2026-12-05", "total": 33600,
        "lines": [{"item_id": tea["id"], "qty": 4000, "price": 8000, "gst_bp": 500, "called": "Tata Tea 250"}]})
    assert shop.ok("POST", "/api/purchases/file", content=file)["lines"][1]["item_id"] == tea["id"]
    csv = b"Product,Quantity,Price,Invoice Number\nSoap,1,10,A1\nTea,1,10,A2\n"
    assert "2 bills" in shop.owner.post("/api/purchases/file", content=csv).text
    assert "titles" in shop.owner.post("/api/purchases/file", content=b"a,b\n1,2\n").text


def test_reading_files_of_other_software():
    bill = bill_of([("Particulars", "Billed Qty", "Rate", "CGST %", "SGST %", "IGST Amount", "GST"), ("Dal", "2 kg", "₹1,100.50", 2.5, 2.5, 0, "")])
    assert (bill.lines[0].qty, bill.lines[0].rate_before_tax, bill.lines[0].gst_percent, bill.igst) == (2, 1100.5, 5, False)
    amounts = bill_of([("Item", "Qty", "Rate", "GST"), ("Dal", 1, 100, 45.5)])
    assert amounts.lines[0].gst_percent is None  # An amount, not a rate.
    assert [day_of(one) for one in ("05-12-26", "5 Dec 2026", "2026-12-05T00:00:00", "31/02/2026", "soon")] == ["2026-12-05"] * 3 + [None, None]
    assert [day_of(one, last=True) for one in ("Mar-27", "02/2028", "15/03/2027")] == ["2027-03-31", "2028-02-29", "2027-03-15"]


def enter_bill(buyer, bill, mine):
    """The supplier's bill, entered in the shop as it came over."""
    read = buyer.ok("GET", f"/api/suppliers/{buyer.supplier}/bills/{bill['id']}")
    return buyer.ok("POST", "/api/purchases", json={
        "id": str(uuid4()), "supplier_id": buyer.supplier, "supplier_ref": read["number"], "supplier_date": read["day"], "total": read["total"],
        "lines": [{"item_id": mine[line["name"]], "qty": line["qty"], "free": line["free"] or 0, "price": line["price"], "discount": line["discount"] or 0,
                   "gst_bp": line["gst_bp"], "called": line["name"], "their_item": line["their_item"]} for line in read["lines"]]})


@pytest.fixture
def bought(pair):
    seller, buyer = pair
    seller.goods = [seller.item("Lux Soap 100g", 3540, gst=1800, opening=100_000), seller.item("Tata Tea", 10500, gst=500, opening=100_000)]
    seller.sold = seller.sell((seller.goods[0], 10_000), (seller.goods[1], 4_000), paid=[], party=seller.account, party_gstin="27PQRSX1234K1Z5")
    buyer.goods = {"Lux Soap 100g": buyer.item("Lux sabun", 4000, gst=1800)["id"], "Tata Tea": buyer.item("Chai", 11000, gst=500)["id"]}
    buyer.entered = enter_bill(buyer, seller.sold, buyer.goods)
    return seller, buyer


def owed(seller, buyer):
    return seller.ok("GET", f"/api/customers/{seller.account}")["balance"], buyer.ok("GET", f"/api/suppliers/{buyer.supplier}")["balance"]


def test_goods_that_go_back_reach_the_supplier(bought):
    seller, buyer = bought
    assert owed(seller, buyer) == (77_400, 77_400)
    back = str(uuid4())
    buyer.ok("POST", "/api/purchase-returns", json={"id": back, "purchase_id": buyer.entered["id"], "note": "Wet", "lines": [{"line": 1, "qty": 5000}]})
    path = f"/api/purchase-returns/{back}"
    assert buyer.ok("GET", f"{path}/sent") == {"linked": True, "state": None}
    for _ in range(2):  # Sent twice, there once.
        buyer.ok("POST", f"{path}/send")
    [came] = seller.ok("GET", "/api/returns-sent")
    assert (came["bill"], came["party_name"], came["note"], came["lines"]) == (seller.sold["number"], "Raju Kirana", "Wet", [{"line": 1, "qty": 5000, "serials": []}])
    assert buyer.ok("GET", f"{path}/sent")["state"] == "waiting" and owed(seller, buyer) == (77_400, 59_700)
    seller.ok("POST", "/api/returns", json={"id": came["id"], "bill_id": came["bill_id"], "lines": came["lines"], "note": "Wet"})
    assert owed(seller, buyer) == (59_700, 59_700) and seller.ok("GET", "/api/returns-sent") == []
    assert buyer.ok("GET", f"{path}/sent")["state"] == "taken"
    assert [one["entered"] for one in buyer.ok("GET", f"/api/suppliers/{buyer.supplier}/notes")] == [True]
    assert seller.owner.post(f"/api/returns-sent/{came['id']}/refuse").status_code == 409


def test_a_supplier_may_refuse_goods(bought):
    seller, buyer = bought
    back = str(uuid4())
    buyer.ok("POST", "/api/purchase-returns", json={"id": back, "purchase_id": buyer.entered["id"], "lines": [{"line": 2, "qty": 1000}]})
    buyer.ok("POST", f"/api/purchase-returns/{back}/send")
    [came] = seller.ok("GET", "/api/returns-sent")
    assert buyer.owner.post(f"/api/returns-sent/{came['id']}/refuse").status_code == 404  # Only the supplier can.
    seller.ok("POST", f"/api/returns-sent/{came['id']}/refuse")
    assert seller.ok("GET", "/api/returns-sent") == [] and buyer.ok("GET", f"/api/purchase-returns/{back}/sent")["state"] == "refused"


def test_notes_of_the_supplier_fill_in_the_shops_own(bought):
    seller, buyer = bought
    seller.ok("POST", "/api/returns", json={"id": str(uuid4()), "bill_id": seller.sold["id"], "lines": [{"line": 2, "qty": 1000}]})
    seller.ok("POST", "/api/bill-notes", json={"id": str(uuid4()), "original_id": seller.sold["id"], "change": "less", "note": "Rate", "lines": [{"line": 1, "amount": 1180}]})
    seller.ok("POST", "/api/bill-notes", json={"id": str(uuid4()), "original_id": seller.sold["id"], "change": "more", "note": "Rate", "lines": [{"line": 1, "amount": 2360}]})
    path = f"/api/suppliers/{buyer.supplier}/notes"
    notes = {one["kind"]: one for one in buyer.ok("GET", path)}
    assert set(notes) == {"goods", "less", "more"} and not any(one["entered"] for one in notes.values())
    for kind, one in notes.items():
        body = buyer.ok("GET", f"{path}/{one['id']}")
        assert (body["kind"], body["purchase_id"]) == (kind, buyer.entered["id"])
        if kind == "goods":
            buyer.ok("POST", "/api/purchase-returns", json={key: body[key] for key in ("id", "purchase_id", "lines", "note")})
        else:
            lines = [{"line": line["line"], "amount": line["amount"]} for line in body["lines"]]
            buyer.ok("POST", "/api/purchase-notes", json={"id": body["id"], "original_id": body["purchase_id"], "change": kind, "lines": lines, "note": body["note"]})
    assert all(one["entered"] for one in buyer.ok("GET", path))
    theirs, ours = owed(seller, buyer)
    assert theirs == ours == 77_400 - 10_500 - 1180 + 2360
    # Another customer's note stays out of sight.
    other = seller.party("customer", "Somebody else")
    hidden = seller.sell((seller.goods[0], 1000), paid=[], party=other)
    note = str(uuid4())
    seller.ok("POST", "/api/returns", json={"id": note, "bill_id": hidden["id"], "lines": [{"line": 1, "qty": 1000}]})
    assert buyer.owner.get(f"{path}/{note}").status_code == 404 and len(buyer.ok("GET", path)) == 3


def test_what_does_not_fit_is_said(pair):
    seller, buyer = pair
    soap = buyer.item("Soap", 4000, gst=1800)
    purchase = buyer.ok("POST", "/api/purchases", json={
        "id": str(uuid4()), "supplier_id": buyer.supplier, "supplier_ref": "NOT-THEIRS", "supplier_date": str(today()), "total": 17700, "lines": [{"item_id": soap["id"], "qty": 5000, "price": 3000, "gst_bp": 1800}]})
    back = str(uuid4())
    buyer.ok("POST", "/api/purchase-returns", json={"id": back, "purchase_id": purchase["id"], "lines": [{"line": 1, "qty": 1000}]})
    assert "has no bill NOT-THEIRS" in buyer.owner.post(f"/api/purchase-returns/{back}/send").text
    # A note about a bill that the shop never entered.
    bill = seller.sell((seller.item("Tea", 10500, gst=500, opening=5000), 2000), paid=[], party=seller.account)
    note = str(uuid4())
    seller.ok("POST", "/api/returns", json={"id": note, "bill_id": bill["id"], "lines": [{"line": 1, "qty": 1000}]})
    assert f"Enter their bill {bill['number']} first" in buyer.owner.get(f"/api/suppliers/{buyer.supplier}/notes/{note}").text


def test_batches_first():
    from app.linked_returns import spread
    rows = [{"line": 1, "item_id": "a", "qty": 5000, "batches": {"b1"}}, {"line": 2, "item_id": "a", "qty": 5000, "batches": {"b2"}}]
    one = {"item_id": "a", "name": "Dolo", "qty": 6000, "batches": {"b2"}, "serials": []}
    assert [(row["line"], row["qty"]) for row in spread([one], rows, "qty")] == [(2, 5000), (1, 1000)]
