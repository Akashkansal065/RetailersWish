"""What a comparison with ERPNext showed to be missing."""

import io
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

from openpyxl import Workbook
from test_accounts import balance
from test_found_by_comparing import hire, make
from test_goods_in import books_balance, line, purchase
from test_insights import buy, period
from test_offers import SHARED

from app.core import today
from app.offers import best_offers


def new(**more):
    return {"id": str(uuid4()), **more}


def flags(shop, bill):
    return shop.ok("GET", f"/api/bills/{bill['id']}")["flags"]


def test_dues_that_are_let_go(shop):
    soap, meena, mehta = shop.item("Soap", 12000), shop.party("customer", "Meena"), shop.party("supplier", "Mehta", opening=500)
    shop.sell((soap, 1000), party=meena, paid=[("cash", 11970)])
    shop.ok("PATCH", "/api/business", json={"let_go_limit": 20})
    shop.add("ravi")
    shop.ok("PATCH", f"/api/roles/{shop.role('Cashier')}", json={"permissions": ["customers.payments.edit", "customers.list.view"]})
    ravi, path = shop.sign_in("ravi"), f"/api/customers/{meena}/let-go"
    assert ravi.post(path, json=new(amount=30, note="Small")).status_code == 403
    assert shop.owner.post(path, json=new(amount=31, note="Small")).status_code == 422
    entry = new(amount=30, note="Small")
    for _ in range(2):
        shop.ok("POST", path, json=entry)
    shop.ok("POST", f"/api/suppliers/{mehta}/let-go", json=new(amount=500, note="They forgot it"))
    assert shop.balance("customer", meena) == 0 and balance(shop, "let_go") == 30 - 500
    books_balance(shop)
    shop.ok("POST", f"/api/customers/{meena}/payments/{entry['id']}/cancel")
    assert shop.balance("customer", meena) == 30 and balance(shop, "let_go") == -500
    books_balance(shop)


def test_the_usual_credit_and_a_few_rupees_overdue(shop, admin):
    soap = shop.item("Soap", 10000)
    shop.ok("PATCH", "/api/business", json={"usual_credit": 15000, "overdue_ignore": 500})
    shop.add("ravi")
    ravi = shop.sign_in("ravi")
    meena, asha = shop.party("customer", "Meena"), shop.party("customer", "Asha", credit_limit=100000, credit_days=0)
    assert flags(shop, shop.sell((soap, 1000), who=ravi, party=meena, paid=[])) == []
    assert flags(shop, shop.sell((soap, 1000), who=ravi, party=meena, paid=[])) == ["Above the customer's credit limit"]
    assert flags(shop, shop.sell((soap, 1000), who=ravi, party=asha, paid=[("cash", 9500)])) == []
    customers = {c["name"]: c for c in shop.ok("GET", f"/api/counter-data?code={shop.counter}")["customers"]}
    assert (customers["Asha"]["overdue"], customers["Meena"]["credit_left"]) == (0, -5000)


def test_slabs_count_everything_they_cover():
    offer = lambda name, least, value: {"id": name, "kind": "percent", "scope": "category", "scope_name": "Soap", "value": value,
                                        "buy": 0, "get": 0, "spend": 0, "items": [], "least": least}
    offers = [offer("a", 10000, 500), offer("b", 20000, 1000)]
    lines = lambda *qty: [{"item": {"id": str(i), "category": "soap", "brand": ""}, "price": 1000, "qty": q, "wholesale": False}
                          for i, q in enumerate(qty)]
    assert best_offers(lines(5000, 4000), offers) == [[], []]
    assert best_offers(lines(6000, 4000), offers) == [[("a", 300)], [("a", 200)]]
    assert best_offers(lines(10000, 10000), offers) == [[("b", 1000)], [("b", 1000)]]
    assert any("least" in one for case in SHARED for one in case["offers"])  # The counter checks the same.


def test_an_old_quotation_and_a_typed_price(shop):
    soap, veg = shop.item("Soap", 10000), shop.item("Tomato", 4000, ask_price=True, mrp=5000)
    quote = new(kind="quote", due=str(today() - timedelta(days=1)), lines=[{"item_id": soap["id"], "qty": 1000, "price": 8000}])
    shop.ok("POST", "/api/sale-orders", json=quote)
    assert shop.ok("GET", f"/api/sale-orders/{quote['id']}")["expired"] is True
    shop.add("ravi")
    ravi, cheap = shop.sign_in("ravi"), {**soap, "price": 8000}
    assert flags(shop, shop.sell((cheap, 1000), who=ravi, order_id=quote["id"])) == ["Price differs from the item list"]
    assert flags(shop, shop.sell((cheap, 1000), order_id=quote["id"])) == []
    assert flags(shop, shop.sell(({**veg, "price": 3500}, 1000))) == []
    assert flags(shop, shop.sell(({**veg, "price": 5500}, 1000))) == ["Sold above the MRP"]


def test_a_discount_limit_for_one_role(shop):
    soap = shop.item("Soap", 10000)
    shop.add("ravi")
    ravi = shop.sign_in("ravi")
    shop.ok("PATCH", f"/api/roles/{shop.role('Cashier')}", json={"discount_limit": 2})
    assert flags(shop, shop.sell((soap, 1000, 500), who=ravi)) == ["Discount above the limit"]
    assert ravi.get(f"/api/counter-data?code={shop.counter}").json()["business"]["discount_limit"] == 2
    assert shop.ok("GET", f"/api/counter-data?code={shop.counter}")["business"]["discount_limit"] == 10


def test_selling_more_than_there_is(shop):
    soap = shop.item("Soap", 10000, opening=1000)
    assert flags(shop, shop.sell((soap, 2000))) == []
    shop.ok("PATCH", "/api/business", json={"stock_check": "stop"})
    assert flags(shop, shop.sell((soap, 1000))) == ["Sold more than was in stock"]


def test_finding_a_lost_bill(shop):
    phone, meena = shop.item("Phone", 1000000), shop.party("customer", "Meena", phone="98110 22222")
    bill = shop.sell((phone, 1000), party=meena)
    find = lambda text: [b["id"] for b in shop.ok("GET", "/api/bills", params={"search": text})]
    assert find("9811022222") == find("phone") == [bill["id"]]
    assert find("9811099999") == []


def test_a_batch_that_is_called_back(shop):
    syrup, supplier = shop.item("Syrup", 10000, tracks_batches=True), shop.party("supplier", "Mehta")
    for number, days in (("B1", 30), ("B2", 90)):
        buy(shop, syrup, supplier, 5000, 5000, batch={"number": number, "expires": str(today() + timedelta(days=days))})
    first = next(b for b in shop.ok("GET", "/api/batches") if b["number"] == "B1")
    shop.ok("PATCH", f"/api/batches/{first['id']}", json={"stopped": True})
    shop.sell((syrup, 1000))
    assert {b["number"]: b["qty"] for b in shop.ok("GET", "/api/batches")} == {"B1": 5000, "B2": 4000}
    assert [b["number"] for b in shop.ok("GET", f"/api/counter-data?code={shop.counter}")["batches"]] == ["B2"]


def test_what_is_made_has_a_shelf_life_and_can_be_undone(shop):
    supplier = shop.party("supplier", "Mehta")
    milk = shop.item("Milk", 6000, tracks_batches=True)
    barfi = shop.item("Barfi", 60000, tracks_batches=True, shelf_days=7)
    old = str(today() - timedelta(days=1))
    buy(shop, milk, supplier, 5000, 3000, batch={"number": "OLD", "expires": old})
    buy(shop, milk, supplier, 5000, 4000, batch={"number": "NEW", "expires": str(today() + timedelta(days=3))})
    make_it = lambda qty: new(item_id=barfi["id"], qty=1000, lines=[{"item_id": milk["id"], "qty": qty}])
    assert shop.owner.post("/api/productions", json=make_it(5000)).status_code == 409  # Some of it is expired.
    body = make_it(4000)
    shop.ok("POST", "/api/productions", json=body)
    made = next(b for b in shop.ok("GET", "/api/batches") if b["item"] == "Barfi")
    assert made["expires"] == str(today() + timedelta(days=7)) and made["number"].startswith("M")
    before = books_balance(shop)[1]["net_profit"]
    for _ in range(2):
        shop.ok("POST", f"/api/productions/{body['id']}/undo")
    assert {b["number"]: b["qty"] for b in shop.ok("GET", "/api/batches")} == {"OLD": 3000, "NEW": 4000}
    assert shop.ok("GET", "/api/productions")[0]["undone"] is True
    assert books_balance(shop)[1]["net_profit"] == before
    again = make_it(4000)
    shop.ok("POST", "/api/productions", json=again)
    shop.sell((barfi, 1000))
    assert shop.owner.post(f"/api/productions/{again['id']}/undo").status_code == 409


def test_repacking_never_lasts_longer_than_the_sack(shop):
    sack, bag = shop.item("Atta loose", 5000, tracks_batches=True), shop.item("Atta 1 kg", 6000, tracks_batches=True, shelf_days=60)
    until = today() + timedelta(days=20)
    buy(shop, sack, shop.party("supplier", "Mehta"), 4000, 10000, batch={"number": "S1", "expires": str(until)})
    body = new(from_item=sack["id"], from_qty=5000, to_item=bag["id"], to_qty=5000)
    shop.ok("POST", "/api/repacks", json=body)
    assert next(b for b in shop.ok("GET", "/api/batches") if b["item"] == "Atta 1 kg")["expires"] == str(until)
    shop.ok("POST", f"/api/repacks/{body['id']}/undo")
    assert shop.stock() == {"Atta loose": 10000, "Atta 1 kg": 0} and shop.ok("GET", "/api/repacks")[0]["undone"]


def test_opening_stock_with_batches(shop):
    sheet = Workbook()
    for row in (["Name", "Selling price", "MRP", "Batch", "Expiry", "Opening stock"], ["Crocin", 20, 22, "A1", "03/27", 10],
                ["Crocin", 21, 23, "A2", date(2027, 9, 15), 5], ["Soap", 30, None, None, None, 7]):
        sheet.active.append(row)
    file = io.BytesIO()
    sheet.save(file)
    done = shop.ok("POST", "/api/items/import?save=true", content=file.getvalue())
    assert (done["new"], done["errors"], done["saved"]) == (2, [], True)
    assert [(b["number"], b["expires"], b["qty"], b["mrp"]) for b in shop.ok("GET", "/api/batches")] == [
        ("A1", "2027-03-31", 10000, 2200), ("A2", "2027-09-15", 5000, 2300)]
    assert shop.stock() == {"Crocin": 15000, "Soap": 7000}
    bad = shop.ok("POST", "/api/items/import", content=b"Name,Selling price,Batch,Expiry\nX,1,B,soon\n")
    assert "not an expiry date" in bad["errors"][0]["problem"]


def test_stock_on_an_earlier_day_and_losses(shop, admin):
    soap = shop.item("Soap", 5000, opening=10000, cost=3000)
    admin.execute("ALTER TABLE stock_moves DISABLE TRIGGER keep_ledger")
    admin.execute("UPDATE stock_moves SET at = now() - interval '40 days' WHERE item_id = %s", (soap["id"],))
    admin.execute("ALTER TABLE stock_moves ENABLE TRIGGER keep_ledger")
    shop.sell((soap, 2000))
    shop.ok("POST", "/api/stock/corrections", json=new(item_id=soap["id"], change=-1000, reason="Damaged: fell down"))
    [row] = shop.ok("GET", f"/api/reports/stock-days?{period()}")
    assert [row[key] for key in ("before", "came", "sold", "corrected", "other", "after", "value")] == [10000, 0, -2000, -1000, 0, 7000, 21000]
    earlier = today() - timedelta(days=5)
    [row] = shop.ok("GET", f"/api/reports/stock-days?start={earlier}&end={earlier}")
    assert (row["after"], row["value"]) == (10000, 30000)
    [lost] = shop.ok("GET", f"/api/reports/losses?{period()}")
    assert (lost["reason"], lost["qty"], lost["value"]) == ("Damaged", -1000, -3000)


def test_profit_by_customer(shop):
    soap, meena = shop.item("Soap", 5000, cost=3000), shop.party("customer", "Meena")
    shop.sell((soap, 1000), party=meena)
    shop.sell((soap, 2000))
    for by in ("customer", "salesperson", "beat", "store"):
        rows = shop.ok("GET", f"/api/reports/profit?{period()}&by={by}")
        assert sum(row["sales"] - row["cost"] for row in rows) == 6000
    rows = shop.ok("GET", f"/api/reports/profit?{period()}&by=customer")
    assert {row["label"]: row["sales"] for row in rows} == {"Meena": 5000, "": 10000}


def test_where_the_money_went(shop):
    soap, supplier, meena = shop.item("Soap", 5000), shop.party("supplier", "Mehta"), shop.party("customer", "Meena")
    purchase(shop, supplier, [line(soap, 10000, 3000)], 30000, payments=[{"method": "bank", "amount": 20000}])
    shop.sell((soap, 3000), party=meena, paid=[("cash", 10000), ("upi", 2000)])
    shop.ok("POST", "/api/expenses", json=new(method="cash", amount=1000, category="Tea"))
    found = shop.ok("GET", f"/api/reports/cash-flow?{period()}")
    assert found["after"] - found["before"] == sum(part["amount"] for part in found["parts"]) == 10000 + 2000 - 20000 - 1000
    month = shop.ok("GET", "/api/reports/months")[-1]
    assert month["profit"] == books_balance(shop)[1]["net_profit"] == 15000 - 9000 - 1000
    assert (month["sales"], month["cost"], month["expenses"]) == (15000, 9000, 1000)


def test_a_payment_from_the_bank_statement(shop):
    meena, day = shop.party("customer", "Meena", opening=5000), str(today() - timedelta(days=2))
    shop.ok("POST", "/api/bank/lines", json={"lines": [{"day": day, "text": "NEFT MEENA", "amount": 5000}]})
    [row] = shop.ok("GET", "/api/bank")["waiting"]
    body = new(party_id=meena)
    for _ in range(2):
        shop.ok("POST", f"/api/bank/lines/{row['id']}/payment", json=body)
    assert shop.balance("customer", meena) == 0
    found = shop.ok("GET", "/api/bank")
    assert found["waiting"] == found["entries"] == [] and balance(shop, "bank") == 5000


def test_payments_on_an_earlier_day(shop):
    meena, day = shop.party("customer", "Meena", opening=5000), str(today() - timedelta(days=3))
    path = f"/api/customers/{meena}/payments"
    assert shop.owner.post(path, json=new(amount=100, method="cash", day=day)).status_code == 422
    assert shop.owner.post(path, json=new(amount=100, method="bank", day=str(today() + timedelta(days=1)))).status_code == 422
    shop.ok("POST", path, json=new(amount=100, method="bank", day=day))
    shop.ok("POST", "/api/expenses", json=new(amount=200, method="upi", category="Rent", day=day))
    assert [e["day"] for e in shop.ok("GET", "/api/bank")["entries"]] == [day]
    assert datetime.fromisoformat(shop.ok("GET", f"/api/expenses?start={day}&end={day}")[0]["at"]).astimezone(UTC).date() == date.fromisoformat(day)


def test_equipment_with_gst(shop):
    shop.regular_gst()
    tax = {"supplier": "Cool Ltd", "gstin": "27AAAPL1234C1ZV", "bill_number": "7", "bill_day": str(today()), "gst_bp": 1800}
    body = new(name="Fridge", bought=str(today()), starts=str(today()), cost=5000000, method="line", months=60, paid_by="bank", tax=tax)
    shop.ok("POST", "/api/assets", json=body)
    now = books_balance(shop)[0]
    assert (now["equipment"], now["bank"], now["in_cgst"], now.get("expense:Equipment", 0)) == (5000000, -5900000, 450000, 0)
    gst = shop.ok("GET", f"/api/reports/gst?{period()}")
    assert sum(row["cgst"] for row in gst["expenses"]) == 450000
    shop.ok("POST", f"/api/assets/{body['id']}/remove")
    assert not any(books_balance(shop)[0].values())


def test_goods_that_need_an_eway_bill(shop):
    shop.regular_gst()
    big = shop.sell((shop.item("Machine", 6000000, 1800), 1000), party=shop.party("customer", "Hotel"))
    found = shop.ok("GET", f"/api/einvoices?{period()}")
    assert [one["id"] for one in found["eway"]] == [big["id"]]


def test_holidays_and_extras_on_a_payslip(shop):
    daily = hire(shop, "Asha", joined="2026-10-01", pay_type="daily", amount=100_000)
    ravi = hire(shop, "Ravi", joined="2026-10-01")
    holiday = new(day="2026-10-02", name="Gandhi Jayanti")
    shop.ok("POST", "/api/holidays", json=holiday)
    assert shop.owner.post("/api/holidays", json=new(day="2026-10-02", name="Again")).status_code == 409
    shop.ok("POST", "/api/staff-extras", json=new(employee_ids=[daily, ravi], day="2026-10-20", amount=50_000, note="Diwali"))
    shop.ok("POST", "/api/staff-extras", json=new(employee_ids=[ravi], day="2026-10-21", amount=-10_000, note="Broken glass"))
    people = {p["name"]: p for p in shop.ok("GET", "/api/salaries?month=2026-10")["people"]}
    assert (people["Asha"]["salary"], people["Asha"]["bonus"], people["Asha"]["days"]["holiday"]) == (100_000, 50_000, 1)
    assert (people["Ravi"]["bonus"], people["Ravi"]["deduction"], len(people["Ravi"]["extras"])) == (50_000, 10_000, 2)
    assert make(shop, ravi, "2026-10") == 3_000_000 + 40_000
    assert shop.owner.delete(f"/api/staff-extras/{people['Ravi']['extras'][0]['id']}").status_code == 409
    assert shop.owner.delete(f"/api/holidays/{holiday['id']}").status_code == 409
    shop.ok("DELETE", f"/api/staff-extras/{people['Asha']['extras'][0]['id']}")


def test_when_suppliers_have_to_be_paid(shop):
    shop.party("supplier", "Mehta", opening=5000, credit_days=5)
    [row] = shop.ok("GET", "/api/reports/dues?kind=supplier")
    assert (row["overdue"], row["within_7"]) == (0, 5000)
