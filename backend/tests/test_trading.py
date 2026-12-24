import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest

from app import taxes
from app.core import today

CASES = json.loads((Path(__file__).parents[2] / "shared" / "tax_cases.json").read_text())
PERIOD = f"start={today() - timedelta(days=2)}&end={today() + timedelta(days=1)}"


def new_id():
    return str(uuid4())


def give_back(shop, bill, lines, refunds=(), **more):
    return shop.owner.post("/api/returns", json={
        "id": new_id(), "bill_id": bill["id"],
        "lines": [{"line": line, "qty": qty} for line, qty in lines],
        "refunds": [{"method": m, "amount": a} for m, a in refunds], **more,
    })


@pytest.mark.parametrize("case", CASES)
def test_tax_sums(case):
    amount = taxes.times(case["price"], case["qty"])
    assert amount == case["amount"]
    inside = taxes.inside(amount, case["gst_bp"], case["interstate"])
    half = case["inside_half"]
    assert inside == (case["inside_taxable"], *((0, 0, 2 * half) if case["interstate"] else (half, half, 0)))
    assert inside.total == amount
    on_top = taxes.on_top(amount, case["gst_bp"], False)
    assert on_top == (amount, case["on_top_half"], case["on_top_half"], 0)
    assert taxes.round_off(amount) == case["round_off"]


# ---- Bills ----


def test_a_bill_moves_stock_money_and_tax(shop):
    shop.regular_gst()
    soap = shop.item("Soap", 11800, 1800, opening=10_000, hsn="3401")
    bill = shop.sell((soap, 2000), paid=[("cash", 10000), ("upi", 13600)])
    saved = shop.ok("GET", f"/api/bills/{bill['id']}")
    assert (saved["taxable"], saved["cgst"], saved["sgst"], saved["igst"]) == (20000, 1800, 1800, 0)
    assert (saved["total"], saved["flags"]) == (23600, [])
    assert saved["payments"] == [
        {"method": "cash", "amount": 10000}, {"method": "upi", "amount": 13600}]
    assert shop.stock() == {"Soap": 8000}


def test_loose_goods_and_rounding(shop):
    rice = shop.item("Rice", 6433, opening=50_000)
    bill = shop.sell((rice, 1250))  # 80.4125 rupees, so 80.41, then 80.00
    assert (bill["round_off"], bill["total"]) == (-41, 8000)
    assert shop.stock()["Rice"] == 48_750


def test_igst_for_another_state(shop):
    shop.regular_gst()
    soap = shop.item("Soap", 11800, 1800)
    bill = shop.sell((soap, 1000), place="29", interstate=True)
    saved = shop.ok("GET", f"/api/bills/{bill['id']}")
    assert (saved["cgst"], saved["igst"], saved["flags"]) == (0, 1800, [])


def test_sending_again_changes_nothing(shop):
    soap = shop.item("Soap", opening=5000)
    bill = shop.bill((soap, 1000))
    with ThreadPoolExecutor() as threads:
        results = [r[0] for r in threads.map(lambda _: shop.send(bill), range(8))]
    assert sorted(results) == ["already_saved"] * 7 + ["saved"]
    assert shop.stock() == {"Soap": 4000}
    assert "Something different" in shop.send(bill | {"note": "changed"})[0]


def test_wrong_bills_are_refused_and_do_not_block_others(shop, other_shop):
    soap, theirs = shop.item("Soap"), other_shop.item("Secret")
    customer, supplier = other_shop.party("customer", "Z"), shop.party("supplier", "Y")
    good = shop.sell((soap, 1000))

    def wrong(**change):
        return shop.bill((soap, 1000)) | change

    unpaid = shop.bill((soap, 1000), paid=[])
    taxed = shop.bill((soap | {"gst_bp": 1800}, 1000))
    taxed["lines"][0]["gst_bp"] = 1800
    results = shop.send(
        wrong(total=1), wrong(number="S1/2627/999999"), wrong(seq=good["seq"], number=good["number"]),
        shop.bill((theirs, 1000)), wrong(party_id=customer), wrong(party_id=supplier), unpaid, taxed,
        wrong(counter="S9", number="S9"), wrong(user_id=new_id()), {"id": "nonsense"},
        shop.bill((soap, 1000, 10001)), wrong(payments=[{"method": "cash", "amount": 10001}]),
        shop.bill((soap, 1000)),
    )
    assert results[-1] == "saved"
    assert "saved" not in results[:-1] and "already_saved" not in results[:-1]
    assert "already has this number" in results[2]
    assert "needs a customer" in results[6]
    assert len(shop.ok("GET", "/api/bills")) == 2


def test_unusual_bills_are_saved_and_flagged(shop):
    soap = shop.item("Soap", 10000)
    shop.add("ravi")
    ravi = shop.sign_in("ravi")
    shop.sell((soap, 1000, 1000), who=ravi)
    shop.sell((soap, 1000, 5000))  # The owner may go above the limit.
    big = shop.sell((soap, 1000, 1001), who=ravi)
    cheap = shop.sell((soap | {"price": 100}, 1000))
    late = shop.sell((soap, 1000), at=datetime.now(UTC) - timedelta(days=9))
    ahead = shop.sell((soap, 1000), at=datetime.now(UTC) + timedelta(hours=5))
    days = f"start={today() - timedelta(days=10)}&end={today() + timedelta(days=1)}"
    rows = shop.ok("GET", f"/api/bills?{days}&to_check=true")
    flagged = {row["id"]: row["flags"] for row in rows}
    assert flagged == {
        big["id"]: ["Discount above the limit"], cheap["id"]: ["Price differs from the item list"],
        late["id"]: ["Sent more than 7 days late"], ahead["id"]: ["The counter's clock was ahead"],
    }


def test_cashiers_see_their_own_bills_and_no_cost(shop):
    soap = shop.item("Soap", cost=7000, opening=5000)
    shop.add("ravi")
    ravi = shop.sign_in("ravi")
    owners, own = shop.sell((soap, 1000)), shop.sell((soap, 1000), who=ravi)
    assert [b["id"] for b in shop.ok("GET", "/api/bills", ravi)] == [own["id"]]
    assert ravi.get(f"/api/bills/{owners['id']}").status_code == 404
    assert "cost" not in shop.ok("GET", f"/api/bills/{own['id']}", ravi)["lines"][0]
    assert shop.ok("GET", f"/api/bills/{own['id']}")["lines"][0]["cost"] == 7000
    for reply in ("/api/items", "/api/stock", f"/api/counter-data?code={shop.counter}"):
        text = json.dumps(shop.ok("GET", reply, ravi))
        assert "cost" not in text and '"value"' not in text


def test_history_hides_cost(shop):
    soap = shop.item("Soap", cost=7000)
    shop.ok("PATCH", f"/api/items/{soap['id']}", json={"cost": 7500, "price": 9000})
    shop.new_role("Watcher", "history.changes.view", "items.list.view")
    shop.add("wendy", "Watcher")
    seen = shop.ok("GET", "/api/changes", shop.sign_in("wendy"))
    assert [c["after"].get("cost") for c in seen] == [None, None]
    assert seen[0]["after"] == {"price": 9000}
    for_owner = [c for c in shop.ok("GET", "/api/changes") if c["table_name"] == "items"]
    assert for_owner[0]["after"] == {"cost": 7500, "price": 9000}


def test_a_new_device_gets_its_own_series(shop):
    old = new_id()
    codes = [
        shop.ok("POST", "/api/counters", json={"name": "Front", "device_id": device})["code"]
        for device in (old, old, new_id())
    ]
    assert codes == ["S1", "S1", "S2"]
    soap = shop.item("Soap")
    shop.sell((soap, 1000))
    data = shop.ok("GET", f"/api/counter-data?code={shop.counter}")
    assert data["last_seq"]["seq"] == 1


# ---- Returns ----


def test_returning_in_parts_adds_up_to_the_bill(shop):
    shop.regular_gst()
    soap, oil = shop.item("Soap", 3333, 1800), shop.item("Oil", 9999, 500)
    bill = shop.sell((soap, 3000, 100), (oil, 1000))
    whole = shop.ok("GET", f"/api/bills/{bill['id']}")
    parts = []
    for lines in ([(1, 1000)], [(1, 1000), (2, 300)], [(1, 1000), (2, 700)]):
        assert "full amount" in give_back(shop, bill, lines).text
        returned = return_for_cash(shop, bill, lines)
        parts.append(shop.ok("GET", f"/api/returns/{returned['id']}"))
    for part in ("taxable", "cgst", "sgst", "discount", "total"):
        assert sum(p[part] for p in parts) == whole[part], part
    assert give_back(shop, bill, [(1, 1)]).status_code == 409


def return_for_cash(shop, bill, lines):
    total = shop.ok("POST", "/api/returns/preview", json={
        "bill_id": bill["id"], "lines": [{"line": n, "qty": q} for n, q in lines]})["total"]
    reply = give_back(shop, bill, lines, [("cash", total)])
    assert reply.status_code == 201, reply.text
    return reply.json()


def test_return_restores_stock_and_dues(shop):
    soap = shop.item("Soap", 10000, opening=5000)
    asha = shop.party("customer", "Asha")
    bill = shop.sell((soap, 3000), paid=[("cash", 10000)], party=asha)
    assert shop.balance("customer", asha) == 20000
    assert give_back(shop, bill, [(1, 1000)]).status_code == 201
    assert shop.balance("customer", asha) == 10000
    assert shop.stock() == {"Soap": 3000}
    too_much = give_back(shop, bill, [(1, 1000)], [("cash", 10001)])
    assert too_much.status_code == 422 and shop.stock() == {"Soap": 3000}


def test_two_returns_at_once_cannot_return_too_much(shop):
    soap = shop.item("Soap", 10000)
    bill = shop.sell((soap, 1000))
    with ThreadPoolExecutor() as threads:
        codes = list(threads.map(
            lambda _: give_back(shop, bill, [(1, 1000)], [("cash", 10000)]).status_code, range(6)))
    assert sorted(codes) == [201] + [409] * 5


# ---- Purchases ----


def buy(shop, supplier, lines, total, ref="INV-1", **more):
    body = {
        "id": new_id(), "supplier_id": supplier, "supplier_ref": ref, "supplier_date": str(today()),
        "lines": [{"item_id": i["id"], "qty": q, "price": p, "gst_bp": g, **x}
                  for i, q, p, g, x in lines], "total": total, **more,
    }
    return body, shop.owner.post("/api/purchases", json=body)


def test_purchase_updates_stock_cost_price_and_dues(shop):
    shop.regular_gst()
    soap, supplier = shop.item("Soap", 11800, 1800), shop.party("supplier", "HUL")
    line = (soap, 10_000, 8000, 1800, {"new_price": 12500, "new_mrp": 13000})
    body, reply = buy(shop, supplier, [line], 94400, payments=[{"method": "bank", "amount": 50000}])
    assert reply.status_code == 201, reply.text
    item = shop.ok("GET", "/api/items")[0]
    assert (item["stock"], item["cost"], item["price"], item["mrp"]) == (10_000, 8000, 12500, 13000)
    assert shop.balance("supplier", supplier) == 44400
    assert shop.owner.post("/api/purchases", json=body).json()["number"] == reply.json()["number"]
    assert shop.stock() == {"Soap": 10_000}
    _, again = buy(shop, supplier, [line], 94400, ref="inv-1")
    assert again.status_code == 409 and "already entered" in again.text

    back = {"id": new_id(), "purchase_id": body["id"], "lines": [{"line": 1, "qty": 10_000}]}
    assert shop.owner.post("/api/purchase-returns", json=back).status_code == 201
    assert shop.balance("supplier", supplier) == -50000  # The supplier now owes the shop.
    assert shop.stock() == {"Soap": 0}
    assert buy(shop, supplier, [line], 94400)[1].status_code == 201


def test_purchase_total_must_match_the_lines(shop):
    soap, supplier = shop.item("Soap"), shop.party("supplier", "HUL")
    line = (soap, 1000, 10000, 1800, {})
    assert buy(shop, supplier, [line], 12801)[1].status_code == 422
    assert buy(shop, supplier, [line], 12800)[1].status_code == 201


def test_tax_is_part_of_the_cost_when_it_cannot_be_claimed(shop):
    soap, supplier = shop.item("Soap"), shop.party("supplier", "HUL")
    buy(shop, supplier, [(soap, 2000, 10000, 1800, {})], 23600)
    assert shop.ok("GET", "/api/items")[0]["cost"] == 11800


# ---- Money ----


def test_payments_and_cancelling(shop):
    asha = shop.party("customer", "Asha", opening=50000)
    payment = {"id": new_id(), "method": "upi", "amount": 20000}
    for _ in range(2):
        shop.ok("POST", f"/api/customers/{asha}/payments", json=payment)
    assert shop.balance("customer", asha) == 30000
    for _ in range(2):
        shop.ok("POST", f"/api/customers/{asha}/payments/{payment['id']}/cancel")
    assert shop.balance("customer", asha) == 50000
    book = shop.ok("GET", f"/api/daybook?{PERIOD}")
    assert book["totals"] == [{"method": "upi", "money_in": 20000, "money_out": 20000}]


def test_cash_closing(shop):
    soap = shop.item("Soap", 10000)
    shop.sell((soap, 2000), paid=[("cash", 15000), ("upi", 5000)])
    tea = {"id": new_id(), "method": "cash", "amount": 3000, "category": "Tea"}
    wrong = tea | {"id": new_id()}
    for expense in (tea, tea, wrong):
        shop.ok("POST", "/api/expenses", json=expense)
    shop.ok("POST", f"/api/expenses/{wrong['id']}/cancel")
    assert shop.ok("GET", "/api/closing")["now"]["expected"] == 12000
    closing = {"id": new_id(), "counted": 11900, "kept": 2000}
    for _ in range(2):
        assert shop.ok("POST", "/api/closing", json=closing)["difference"] == -100
    # A bill made yesterday without internet arrives after the closing, and still counts.
    shop.sell((soap, 1000), at=datetime.now(UTC) - timedelta(days=1))
    assert shop.ok("GET", "/api/closing")["now"]["expected"] == 12000
    assert shop.owner.post("/api/closing", json=closing | {"id": new_id(), "kept": 12000}).status_code == 422


# ---- Reports ----


def test_gst_report_and_other_totals_agree(shop):
    shop.regular_gst()
    soap = shop.item("Soap", 11800, 1800, hsn="3401", cost=8000)
    rice = shop.item("Rice", 10500, 500, hsn="1006")
    salt = shop.item("Salt", 2000, 0, hsn="2501", cost=1000)
    company = shop.party("customer", "Acme", gstin="27AAAAA0000A1Z5")
    b2b = shop.sell((soap, 2000), party=company, party_name="Acme", party_gstin="27AAAAA0000A1Z5")
    small = shop.sell((soap, 1000), (rice, 1000), (salt, 1000))
    shop.sell((soap, 10_000), place="29", interstate=True)          # 1,180 rupees: small
    large = shop.sell((soap, 1_000_000), place="29", interstate=True)  # 1,18,000 rupees: large
    assert give_back(shop, b2b, [(1, 1000)], [("cash", 11800)]).status_code == 201
    assert give_back(shop, small, [(2, 1000)], [("cash", 10500)]).status_code == 201
    supplier = shop.party("supplier", "HUL")
    buy(shop, supplier, [(soap, 1000, 8000, 1800, {})], 9440)

    gst = shop.ok("GET", f"/api/reports/gst?{PERIOD}")
    assert [(r["number"], r["taxable"], r["cgst"]) for r in gst["b2b"]] == [(b2b["number"], 20000, 1800)]
    assert [(r["original_number"], r["taxable"]) for r in gst["b2b_returns"]] == [(b2b["number"], 10000)]
    assert [(r["number"], r["igst"]) for r in gst["b2c_large"]] == [(large["number"], 1_800_000)]
    b2c = {(r["place"], r["gst_bp"]): (r["taxable"], r["cgst"], r["igst"]) for r in gst["b2c"]}
    assert b2c == {
        ("27", 0): (2000, 0, 0), ("27", 500): (0, 0, 0), ("27", 1800): (10000, 900, 0),
        ("29", 1800): (100_000, 0, 18000),
    }
    assert [(r["gst_bp"], r["taxable"], r["cgst"]) for r in gst["purchases"]] == [(1800, 8000, 720)]
    assert [(d["series"], d["count"], d["missing"]) for d in gst["documents"]] == [
        ("S1", 4, 0), ("CN", 2, 0)]

    by_hsn = sum(r["taxable"] + r["cgst"] + r["sgst"] + r["igst"] for r in gst["hsn"])
    sales = {by: sum(r["total"] for r in shop.ok("GET", f"/api/reports/sales?{PERIOD}&by={by}"))
             for by in ("day", "item", "cashier", "payment")}
    assert set(sales.values()) == {by_hsn}

    profit = {r["label"]: r for r in shop.ok("GET", f"/api/reports/profit?{PERIOD}&by=item")}
    assert (profit["Salt"]["sales"], profit["Salt"]["cost"]) == (2000, 1000)
    assert (profit["Soap"]["sales"], profit["Soap"]["cost"]) == (10_120_000, 8_096_000)


def test_missing_bill_numbers_are_reported(shop):
    soap = shop.item("Soap")
    shop.sell((soap, 1000))
    shop.bill((soap, 1000))  # Made on the counter but never sent.
    shop.sell((soap, 1000))
    assert shop.ok("GET", f"/api/reports/gst?{PERIOD}")["documents"][0]["missing"] == 1


def test_today(shop):
    soap = shop.item("Soap", 10000, opening=3000, low_stock=2000)
    asha = shop.party("customer", "Asha")
    shop.sell((soap, 1000), paid=[], party=asha)
    now = shop.ok("GET", "/api/reports/today")
    assert (now["bills"], now["sales"], now["low_stock"], now["customer_dues"]) == (1, 10000, 1, 10000)


# ---- Keeping shops apart ----


def test_other_shops_records_cannot_be_used(shop, other_shop):
    item, supplier = other_shop.item("Secret"), other_shop.party("supplier", "HUL")
    own_item, own_supplier = shop.item("Soap"), shop.party("supplier", "HUL")
    bill = other_shop.sell((item, 1000))
    assert buy(shop, own_supplier, [(item, 1000, 100, 0, {})], 100)[1].status_code == 422
    assert buy(shop, supplier, [(own_item, 1000, 100, 0, {})], 100)[1].status_code == 404
    assert give_back(shop, bill, [(1, 1000)], [("cash", 10000)]).status_code == 404
    assert shop.owner.get(f"/api/bills/{bill['id']}").status_code == 404
    correction = {"id": new_id(), "item_id": item["id"], "change": 1000, "reason": "x"}
    assert shop.owner.post("/api/stock/corrections", json=correction).status_code == 404
    assert shop.owner.patch(f"/api/items/{item['id']}", json={"price": 1}).status_code == 404
    pay = {"id": new_id(), "method": "cash", "amount": 1}
    assert shop.owner.post(f"/api/suppliers/{supplier}/payments", json=pay).status_code == 404
    assert "already" in shop.send(shop.bill((own_item, 1000)) | {"id": bill["id"]})[0]
