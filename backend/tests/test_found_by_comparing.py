"""Mistakes that a comparison with ERPNext brought to light. Each test failed before its fix."""

from datetime import timedelta
from uuid import uuid4

from test_accounts import balance
from test_goods_in import books_balance, costs, line, purchase
from test_insights import buy, period
from test_orders import order as purchase_order

from app.core import today


def receipt(shop, supplier, *lines, **more):
    body = {"id": str(uuid4()), "supplier_id": supplier, "lines": [
        {"item_id": item["id"], "qty": qty, "cost": cost} for item, qty, cost in lines], **more}
    shop.ok("POST", "/api/receipts", json=body)
    return body["id"]


def give_back(shop, bill, qty=1000, amount=None, **more):
    return shop.owner.post("/api/returns", json={
        "id": str(uuid4()), "bill_id": bill["id"], "lines": [{"line": 1, "qty": qty}],
        "refunds": [{"method": "cash", "amount": amount}] if amount else [], **more})


def test_one_item_on_two_lines_of_an_order(shop):
    pill, meena = shop.item("Pill", 1000, opening=20000), shop.party("customer", "Meena")
    made = str(uuid4())
    shop.ok("POST", "/api/sale-orders", json={"id": made, "kind": "order", "party_id": meena, "hold": True, "lines": [
        {"item_id": pill["id"], "qty": 5000, "price": 1000}, {"item_id": pill["id"], "qty": 5000, "price": 1000}]})
    bill = shop.sell((pill, 6000), party=meena, order_id=made)
    found = shop.ok("GET", f"/api/sale-orders/{made}")
    assert (found["state"], [one["billed"] for one in found["lines"]]) == ("partly", [5000, 1000])
    assert shop.ok("GET", "/api/stock")[0]["held"] == 4000
    shop.sell((pill, 4000), party=meena, order_id=made)
    # What comes back is not ordered again.
    assert give_back(shop, bill, 6000, 6000).status_code == 201
    assert shop.ok("GET", f"/api/sale-orders/{made}")["state"] == "billed"
    assert shop.ok("GET", "/api/stock")[0]["held"] == 0


def test_points_do_not_turn_into_cash(shop):
    shop.ok("PATCH", "/api/business", json={"point_spend": 10000, "point_value": 100})
    soap, meena = shop.item("Soap", 10000), shop.party("customer", "Meena")
    shop.ok("POST", f"/api/customers/{meena}/points", json={"id": str(uuid4()), "points": 50, "note": "Old card"})
    bill = shop.sell((soap, 2000), party=meena, paid=[("cash", 15000)], points={"points": 50, "amount": 5000})
    preview = shop.ok("POST", "/api/returns/preview", json={"bill_id": bill["id"], "lines": [{"line": 1, "qty": 1000}]})
    assert preview == {"total": 10000, "points": 2500}
    assert give_back(shop, bill, 1000, 10000).status_code == 422
    assert give_back(shop, bill, 1000, 7500).status_code == 201
    assert give_back(shop, bill, 1000, 7500).status_code == 201
    assert shop.ok("GET", f"/api/customers/{meena}")["points"] == 50
    assert shop.balance("customer", meena) == 0
    assert books_balance(shop)[0].get("clearing", 0) == 0


def test_a_returned_membership_ends(shop):
    card, meena = shop.item("Gold card", 50000, is_service=True), shop.party("customer", "Meena")
    shop.ok("POST", "/api/member-levels", json={"id": str(uuid4()), "name": "Gold", "months": 12, "item_id": card["id"]})
    shop.sell((card, 1000), party=meena)
    again = shop.sell((card, 1000), party=meena)
    until = shop.ok("GET", f"/api/customers/{meena}")["member_until"]
    assert give_back(shop, again, 1000, 50000).status_code == 201
    found = shop.ok("GET", f"/api/customers/{meena}")
    assert found["member_until"] < until and found["level_id"]
    first = shop.ok("GET", f"/api/bills?start={today()}&end={today()}")[-1]
    assert give_back(shop, first, 1000, 50000).status_code == 201
    found = shop.ok("GET", f"/api/customers/{meena}")
    assert found["level_id"] is None and found["member_until"] is None


def test_the_agreed_price_of_a_repair_is_not_strange(shop):
    part = shop.item("Screen", 90000)
    work = {"id": str(uuid4()), "kind": "repair", "party_name": "Meena", "thing": "Phone",
            "lines": [{"item_id": part["id"], "qty": 1000, "price": 80000}]}
    shop.ok("POST", "/api/workshop", json=work)
    cheap = {**part, "price": 80000}
    assert shop.ok("GET", f"/api/bills/{shop.sell((cheap, 1000), from_id=work['id'])['id']}")["flags"] == []
    assert shop.ok("GET", f"/api/bills/{shop.sell((cheap, 1000))['id']}")["flags"] == ["Price differs from the item list"]


def test_a_bill_at_the_expected_price_changes_no_cost(shop):
    soap, supplier = shop.item("Soap", 20000), shop.party("supplier", "Mehta")
    buy(shop, soap, supplier, 5000)
    came = receipt(shop, supplier, (soap, 10000, 10000))
    shop.sell((soap, 8000))
    assert costs(shop)["Soap"] == 7500
    purchase(shop, supplier, [line(soap, 10000, 10000)], 100000, receipt_ids=[came])
    assert costs(shop)["Soap"] == 7500
    assert books_balance(shop)[1]["net_profit"] == 160000 - 8 * 7500


def test_a_bill_at_another_price_corrects_what_is_left(shop):
    soap, supplier = shop.item("Soap", 20000), shop.party("supplier", "Mehta")
    came = receipt(shop, supplier, (soap, 10000, 10000))
    shop.sell((soap, 4000))
    purchase(shop, supplier, [line(soap, 12000, 11000)], 132000, receipt_ids=[came])
    assert (shop.stock()["Soap"], costs(shop)["Soap"]) == (8000, 11000)
    came = receipt(shop, supplier, (soap, 1000, 11000))
    shop.sell((soap, 9000))
    purchase(shop, supplier, [line(soap, 1000, 12000)], 12000, receipt_ids=[came])
    assert shop.stock()["Soap"] == 0
    books_balance(shop)


def test_one_bill_for_two_orders(shop):
    soap, supplier = shop.item("Soap", 5000), shop.party("supplier", "Mehta")
    orders = [purchase_order(shop, supplier, (soap, 5000))["id"] for _ in range(2)]
    came = [receipt(shop, supplier, (soap, 5000, 1000), order_id=one) for one in orders]
    purchase(shop, supplier, [line(soap, 10000, 1000)], 10000, receipt_ids=came)
    assert [shop.ok("GET", f"/api/orders/{one}")["state"] for one in orders] == ["received", "received"]


def test_a_phone_sold_before_its_bill_is_gone(shop):
    phone, supplier = shop.item("Phone", 1000000, tracks_serials=True), shop.party("supplier", "Mehta")
    came = receipt(shop, supplier, (phone, 2000, 800000))
    bill = shop.bill((phone, 1000))
    bill["lines"][0]["serials"] = ["IMEI1"]
    assert shop.send(bill) == ["saved"]
    purchase(shop, supplier, [line(phone, 2000, 800000, serials=["IMEI1", "IMEI2"])], 1600000, receipt_ids=[came])
    counter = shop.ok("GET", f"/api/counter-data?code={shop.counter}")
    assert [one["number"] for one in counter["serials"]] == ["IMEI2"]
    found = next(one for one in shop.ok("GET", "/api/serials?number=IMEI1"))
    assert found


def test_later_freight_on_two_lines_counts_once(shop):
    soap, supplier = shop.item("Soap", 5000), shop.party("supplier", "Mehta")
    bill = purchase(shop, supplier, [line(soap, 10000, 1000), line(soap, 10000, 1000)], 20000)
    shop.sell((soap, 10000))
    shop.ok("POST", f"/api/purchases/{bill}/charges", json={"id": str(uuid4()), "name": "Freight", "amount": 20000})
    assert costs(shop)["Soap"] == 2000
    # Goods that go back take their freight with them, so the others keep their own cost.
    shop.ok("POST", "/api/purchase-returns", json={"id": str(uuid4()), "purchase_id": bill, "lines": [{"line": 1, "qty": 5000}]})
    assert costs(shop)["Soap"] == 2000


def test_kits_stay_off_supplier_bills_and_transfers(shop):
    tea, hamper, supplier = shop.item("Tea", 10000), shop.item("Hamper", 30000, online=True), shop.party("supplier", "Mehta")
    shop.ok("PUT", f"/api/items/{hamper['id']}/recipe", json={"id": str(uuid4()), "kind": "kit", "lines": [{"item_id": tea["id"], "qty": 1000}]})
    body = {"id": str(uuid4()), "supplier_id": supplier, "supplier_ref": "1", "supplier_date": str(today()), "lines": [line(hamper, 1000, 100)], "total": 100}
    assert shop.owner.post("/api/purchases", json=body).status_code == 422
    shop.ok("PATCH", "/api/business", json={"online": "all"})
    seen = lambda: {i["name"]: i["available"] for i in shop.ok("GET", f"/api/shop/{shop.code}")["items"]}
    assert seen()["Hamper"] is False
    buy(shop, tea, supplier, 100)
    assert seen()["Hamper"] is True


def test_goods_in_stock_cannot_become_a_service(shop):
    soap = shop.item("Soap", 5000, opening=1000)
    assert shop.owner.patch(f"/api/items/{soap['id']}", json={"is_service": True}).status_code == 409
    shop.ok("PATCH", f"/api/items/{soap['id']}", json={"is_service": False, "price": 6000})


def test_equipment_that_was_entered_wrongly(shop):
    body = {"id": str(uuid4()), "name": "Fridge", "bought": "0204-01-01", "starts": "0204-01-01", "cost": 100000, "method": "line", "months": 12}
    assert shop.owner.post("/api/assets", json=body).status_code == 422
    body |= {"bought": str(today()), "starts": str(today()), "paid_by": "bank"}
    shop.ok("POST", "/api/assets", json=body)
    journal = shop.ok("GET", f"/api/journals?{period()}")[0]["id"]
    assert shop.owner.post(f"/api/journals/{journal}/cancel", json={"id": str(uuid4())}).status_code == 409
    shop.ok("POST", f"/api/assets/{body['id']}/remove")
    assert shop.ok("GET", "/api/assets") == []
    assert (balance(shop, "equipment"), balance(shop, "bank")) == (0, 0)


def test_a_cancelled_entry_is_no_match_for_the_bank(shop):
    day, entry = str(today()), str(uuid4())
    shop.ok("POST", "/api/journals", json={"id": entry, "day": day, "lines": [
        {"account": "bank_charges", "amount": 500}, {"account": "bank", "amount": -500}]})
    shop.ok("POST", f"/api/journals/{entry}/cancel", json={"id": str(uuid4())})
    shop.ok("POST", "/api/bank/lines", json={"lines": [{"day": day, "text": "PAYPOINT 7", "amount": -500}]})
    assert shop.ok("GET", "/api/bank")["entries"] == []
    # A rule means whole words, and a line that cannot be written does not stop the others.
    for words, account in (("int", "interest"), ("paypoint", "bank_charges")):
        shop.ok("POST", "/api/bank/rules", json={"id": str(uuid4()), "words": words, "money_in": False, "account": account})
    late = str(today() + timedelta(days=3))
    shop.ok("POST", "/api/bank/lines", json={"lines": [{"day": late, "text": "PAYPOINT 8", "amount": -500}]})
    assert shop.ok("POST", "/api/bank/match") == {"matched": 0, "written": 1}
    assert balance(shop, "bank_charges") == 500 and balance(shop, "interest") == 0


def test_later_freight_counts_once_in_the_profit_of_a_store(shop):
    soap, supplier = shop.item("Soap", 20000), shop.party("supplier", "Mehta")
    bill = purchase(shop, supplier, [line(soap, 10000, 10000)], 100000)
    shop.ok("POST", f"/api/purchases/{bill}/charges", json={"id": str(uuid4()), "name": "Freight", "amount": 10000})
    shop.ok("POST", "/api/expenses", json={"id": str(uuid4()), "method": "cash", "amount": 10000, "category": "Transport"})
    shop.sell((soap, 5000))
    freight = shop.item("Freight", 0, is_service=True)
    second = purchase(shop, supplier, [line(soap, 1000, 10000), line(freight, 1000, 700)], 10700)
    shop.ok("POST", "/api/purchase-notes", json={"id": str(uuid4()), "original_id": second, "change": "less", "note": "Short", "lines": [{"line": 1, "amount": 200}]})
    _, result = books_balance(shop)
    [store] = shop.ok("GET", f"/api/reports/stores?{period()}")
    assert store["profit"] == result["net_profit"] == 100000 - 55000 - 700 + 200


def test_cash_taken_to_the_safe_is_not_missing(shop):
    soap = shop.item("Soap", 10000)
    shift = {"id": str(uuid4()), "opening": 0}
    shop.ok("POST", "/api/shifts", json=shift)
    shop.sell((soap, 3000))
    shop.ok("POST", "/api/closing", json={"id": str(uuid4()), "counted": 30000, "kept": 10000})
    assert shop.ok("GET", f"/api/shifts?{period()}")[0]["expected"]["cash"] == 10000


def hire(shop, name="Ravi", joined="2026-04-01", **more):
    one = str(uuid4())
    shop.ok("POST", "/api/employees", json={"id": one, "name": name, "joined": joined, "store_id": shop.ok("GET", "/api/stores")[0]["id"]})
    shop.ok("POST", f"/api/employees/{one}/pay", json={"id": str(uuid4()), "starts": joined, "pay_type": "monthly", "amount": 3_000_000, **more})
    return one


def make(shop, person, month):
    row = next(p for p in shop.ok("GET", f"/api/salaries?month={month}")["people"] if p["id"] == person)
    shop.ok("POST", "/api/payslips", json={"month": month, "slips": [{"id": str(uuid4()), "employee_id": person, "net": row["net"]}]})
    return row["net"]


def test_somebody_who_left_unpaid_is_still_listed(shop):
    ravi = hire(shop)
    net = make(shop, ravi, "2026-10")
    shop.ok("PATCH", f"/api/employees/{ravi}", json={"left_on": "2026-10-31"})
    found = shop.ok("GET", "/api/salaries?month=2026-11")
    assert found["people"] == [] and [(one["name"], one["due"]) for one in found["left"]] == [("Ravi", net)]


def test_work_dates_stay_as_the_payslip_has_them(shop):
    ravi = hire(shop)
    make(shop, ravi, "2026-10")
    change = lambda **more: shop.owner.patch(f"/api/employees/{ravi}", json=more).status_code
    assert (change(left_on="2026-10-15"), change(joined="2026-10-05"), change(left_on="2026-10-31")) == (409, 409, 204)
    assert (change(left_on="2026-11-15"), change(left_on=None), change(joined="2026-05-01")) == (204, 204, 204)


def test_a_login_ends_with_the_work(shop):
    shop.add("ravi")
    ravi, person = shop.sign_in("ravi"), hire(shop)
    user = next(u["id"] for u in shop.ok("GET", "/api/users") if u["username"] == "ravi")
    shop.ok("POST", f"/api/employees/{person}/pay", json={"id": str(uuid4()), "starts": "2026-04-01", "pay_type": "monthly", "amount": 3_000_000, "user_id": user})
    shop.ok("PATCH", f"/api/employees/{person}", json={"left_on": str(today())})
    assert ravi.get("/api/me").status_code == 200  # Today is still a day of work.
    shop.ok("PATCH", f"/api/employees/{person}", json={"left_on": str(today() - timedelta(days=1))})
    assert ravi.get("/api/me").status_code == 401


def test_the_tax_estimate_counts_months_without_a_payslip(shop):
    found = shop.ok("GET", f"/api/employees/{hire(shop, amount=20_000_000)}/tax")
    assert found["income"] == 12 * 20_000_000 and found["months_left"] + found["months_assumed"] == 12


def test_no_credit_without_a_gstin(shop):
    shop.regular_gst()
    soap = shop.item("Soap", 11800, 1800)
    local = shop.party("supplier", "Local shop", gstin=None)
    body = {"id": str(uuid4()), "supplier_id": local, "supplier_ref": "1", "supplier_date": str(today()),
            "lines": [{"item_id": soap["id"], "qty": 1000, "price": 5000, "gst_bp": 1800}], "total": 5900}
    assert shop.owner.post("/api/purchases", json=body).status_code == 422
    body["lines"][0]["gst_bp"], body["total"] = 0, 5000
    shop.ok("POST", "/api/purchases", json=body)


def test_tonnes_are_not_metres():
    from app.gstr1 import unit_code
    assert (unit_code("MT"), unit_code("tonne"), unit_code("m")) == ("MTS", "MTS", "MTR")
