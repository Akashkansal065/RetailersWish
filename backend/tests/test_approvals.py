import os
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from conftest import PASSWORD
from test_two_steps import turn_on

from app import forget
from app.security import code_at

TODAY = date.today().isoformat()


@pytest.fixture
def desk(shop):
    """Ravi may take returns, correct stock and edit prices, but nothing above the limits."""
    shop.ok("PATCH", "/api/business", json={
        "return_limit": 50000, "correction_limit": 20000, "price_cut_limit": 20})
    shop.new_role("Desk", "billing.counter.edit", "billing.returns.edit", "stock.adjustments.edit",
                  "stock.counts.edit", "items.list.edit", "purchases.bills.edit", "stock.batches.edit")
    shop.add("ravi", "Desk")
    shop.add("maya", "Manager")
    shop.ravi, shop.maya = shop.sign_in("ravi"), shop.sign_in("maya")
    return shop


def ask(shop, reply, body, who=None, **more):
    """What the screen does with a refusal that offers an approval."""
    assert reply.status_code == 409, reply.text
    offer = reply.json()["approval"]
    return shop.ok("POST", "/api/approvals", who or shop.ravi, json={
        "id": str(uuid4()), "kind": offer["kind"], "target": offer["target"], "body": body, **more})


def say(shop, asked, yes=True, who=None, note=""):
    return (who or shop.maya).post(f"/api/approvals/{asked['id']}/decide", json={"approve": yes, "note": note})


def state(shop, asked, who=None):
    return shop.ok("GET", f"/api/approvals/{asked['id']}", who or shop.ravi)["state"]


def returning(shop, qty=6000):
    rice = shop.item("Rice", 10000)
    bill = shop.sell((rice, 8000))
    amount = qty * 10
    return {"id": str(uuid4()), "bill_id": bill["id"], "lines": [{"line": 1, "qty": qty}],
            "refunds": [{"method": "cash", "amount": amount}], "note": "Broken"}


def test_nothing_needs_an_approval_until_the_owner_sets_a_limit(shop):
    shop.new_role("Desk", "billing.returns.edit", "stock.adjustments.edit", "items.list.edit")
    shop.add("ravi", "Desk")
    ravi = shop.sign_in("ravi")
    body = returning(shop)
    assert ravi.post("/api/returns", json=body).status_code == 201


def test_a_large_return_waits_for_a_yes_and_works_once(desk):
    body = returning(desk)
    refused = desk.ravi.post("/api/returns", json=body)
    assert refused.json()["detail"].startswith("This needs an approval: Return of ₹600 on bill S1/")
    assert desk.ok("GET", f"/api/returns?start={TODAY}&end={TODAY}") == []
    asked = ask(desk, refused, body, note="Customer is waiting")
    assert asked["state"] == "waiting"
    assert ask(desk, desk.ravi.post("/api/returns", json=body), body)["id"] == asked["id"]
    assert desk.ravi.post("/api/returns", json=body).status_code == 409
    (row,) = desk.ok("GET", "/api/approvals", desk.maya)
    assert (row["by"], row["state"], row["note"], row["own"]) == ("Ravi", "waiting", "Customer is waiting", False)
    assert "Reason: Broken" in row["text"]
    assert say(desk, asked).status_code == 204
    assert state(desk, asked) == "approved"
    assert desk.ravi.post("/api/returns", json=body | {"note": "Other"}).status_code == 409
    assert desk.ravi.post("/api/returns", json=body).status_code == 201
    assert desk.ravi.post("/api/returns", json=body).status_code == 201  # The same one, sent twice.
    assert state(desk, asked) == "used"
    assert len(desk.ok("GET", f"/api/returns?start={TODAY}&end={TODAY}")) == 1


def test_asking_changes_nothing(desk):
    body = returning(desk)
    ask(desk, desk.ravi.post("/api/returns", json=body), body)
    assert desk.stock()["Rice"] == -8000
    assert desk.ok("GET", f"/api/daybook?start={TODAY}&end={TODAY}")["totals"][0]["money_out"] == 0


def test_an_action_below_the_limit_cannot_be_sneaked_through_by_asking(desk):
    body = returning(desk, qty=2000)
    reply = desk.ravi.post("/api/approvals", json={"id": str(uuid4()), "kind": "return", "body": body})
    assert reply.status_code == 409 and "does not need" in reply.json()["detail"]
    assert desk.stock()["Rice"] == -8000


def test_the_owner_and_manager_need_nobody(desk):
    assert desk.maya.post("/api/returns", json=returning(desk)).status_code == 201


def test_a_no_a_withdrawal_and_a_second_answer(desk):
    body = returning(desk)
    refused = desk.ravi.post("/api/returns", json=body)
    asked = ask(desk, refused, body)
    assert say(desk, asked, yes=False, note="Check the bill").status_code == 204
    assert desk.ok("GET", f"/api/approvals/{asked['id']}", desk.ravi)["answer"] == "Check the bill"
    assert say(desk, asked).status_code == 409
    assert desk.ravi.post("/api/returns", json=body).status_code == 409
    again = ask(desk, refused, body)
    assert again["id"] != asked["id"]
    desk.ok("POST", f"/api/approvals/{again['id']}/withdraw", desk.ravi)
    assert state(desk, again) == "withdrawn"
    assert say(desk, again).status_code == 409


def test_a_yes_is_too_old_after_a_day(desk, admin):
    body = returning(desk)
    asked = ask(desk, desk.ravi.post("/api/returns", json=body), body)
    say(desk, asked)
    admin.execute("ALTER TABLE approvals DISABLE TRIGGER keep_ledger")
    admin.execute("UPDATE approvals SET at = at - interval '25 hours' WHERE id = %s", (asked["id"],))
    admin.execute("ALTER TABLE approvals ENABLE TRIGGER keep_ledger")
    assert state(desk, asked) == "expired"
    assert desk.ravi.post("/api/returns", json=body).status_code == 409


def test_only_the_right_people_answer(desk, other_shop):
    body = returning(desk)
    asked = ask(desk, desk.ravi.post("/api/returns", json=body), body)
    assert say(desk, asked, who=desk.ravi).status_code == 403
    assert say(desk, asked, who=other_shop.owner).status_code == 404
    desk.add("asha")
    asha = desk.sign_in("asha")
    assert asha.get(f"/api/approvals/{asked['id']}").status_code == 404
    # Someone who is promoted after asking still cannot say yes to themselves.
    ravi = next(u["id"] for u in desk.ok("GET", "/api/users") if u["username"] == "ravi")
    desk.ok("PATCH", f"/api/users/{ravi}", json={"role_id": desk.role("Manager")})
    assert say(desk, asked, who=desk.ravi).status_code == 403


def test_the_manager_signs_on_the_cashiers_screen(desk):
    body = returning(desk)
    asked = ask(desk, desk.ravi.post("/api/returns", json=body), body)
    sign = f"/api/approvals/{asked['id']}/sign"

    def signing(username, password=PASSWORD):
        return desk.ravi.post(sign, json={"username": username, "password": password}).status_code

    desk.add("asha")
    assert signing("maya", "wrong password") == 400
    assert signing("nobody") == 400
    assert signing("asha") == 403
    assert signing("ravi") == 403
    assert state(desk, asked) == "waiting"
    assert signing("maya") == 204
    assert desk.ravi.post("/api/returns", json=body).status_code == 201
    (row,) = desk.ok("GET", "/api/approvals")
    assert (row["state"], row["answered_by"]) == ("used", "Maya")
    assert any(not one["ok"] for one in desk.ok("GET", "/api/sign-ins"))


def test_a_manager_with_an_authenticator_app_types_its_code_too(desk):
    secret, step, _ = turn_on(desk, desk.maya)
    body = returning(desk)
    asked = ask(desk, desk.ravi.post("/api/returns", json=body), body)

    def signing(**code):
        return desk.ravi.post(f"/api/approvals/{asked['id']}/sign", json={"username": "maya", "password": PASSWORD, **code}).status_code

    assert signing() == 428
    assert signing(code="000000x") == 400  # 401 would sign out the cashier's screen.
    assert state(desk, asked) == "waiting"
    assert signing(code=code_at(secret, step + 1)) == 204
    assert state(desk, asked) == "approved"


def test_guessing_a_password_at_the_counter_is_stopped(desk):
    body = returning(desk)
    asked = ask(desk, desk.ravi.post("/api/returns", json=body), body)
    guess = {"username": "maya", "password": "wrong password"}
    replies = [desk.ravi.post(f"/api/approvals/{asked['id']}/sign", json=guess).status_code for _ in range(11)]
    assert replies == [400] * 10 + [429]
    assert desk.try_sign_in("maya")[1].status_code == 429


def test_a_manager_of_one_store_answers_only_for_that_store(desk):
    first = desk.ok("GET", "/api/stores")[0]["id"]
    second = desk.ok("POST", "/api/stores", json={"name": "Second"})["id"]
    maya = next(u["id"] for u in desk.ok("GET", "/api/users") if u["username"] == "maya")
    desk.ravi.headers["X-Store"] = first
    desk.owner.headers["X-Store"] = first
    body = returning(desk)
    asked = ask(desk, desk.ravi.post("/api/returns", json=body), body)
    desk.ok("PATCH", f"/api/users/{maya}", json={"store_id": second})
    assert desk.ok("GET", "/api/approvals", desk.maya) == []
    assert say(desk, asked).status_code == 404
    signed = desk.ravi.post(f"/api/approvals/{asked['id']}/sign", json={"username": "maya", "password": PASSWORD})
    assert signed.status_code == 403
    desk.ok("PATCH", f"/api/users/{maya}", json={"store_id": first})
    assert say(desk, asked).status_code == 204


def test_credit_notes_have_the_same_limit(desk):
    rice = desk.item("Rice", 10000)
    bill = desk.sell((rice, 8000))
    body = {"id": str(uuid4()), "original_id": bill["id"], "change": "less", "note": "Wrong price",
            "lines": [{"line": 1, "amount": 60000}], "payments": [{"method": "cash", "amount": 60000}]}
    asked = ask(desk, desk.ravi.post("/api/bill-notes", json=body), body)
    say(desk, asked)
    assert desk.ravi.post("/api/bill-notes", json=body).status_code == 201


def test_taking_stock_off(desk):
    rice = desk.item("Rice", 10000, opening=10000)
    small = {"id": str(uuid4()), "item_id": rice["id"], "change": -2000, "reason": "Torn"}
    assert desk.ravi.post("/api/stock/corrections", json=small).status_code == 204
    more = {"id": str(uuid4()), "item_id": rice["id"], "change": 5000, "reason": "Found"}
    assert desk.ravi.post("/api/stock/corrections", json=more).status_code == 204
    body = {"id": str(uuid4()), "item_id": rice["id"], "counted": 9000, "reason": "Missing"}
    asked = ask(desk, desk.ravi.post("/api/stock/corrections", json=body), body)
    assert asked["text"] == "Take 4 PCS of Rice off the stock, worth ₹400. Reason: Missing"
    say(desk, asked)
    # More came in meanwhile, so the same count would now hide more than was agreed.
    desk.ok("POST", "/api/stock/corrections", json={
        "id": str(uuid4()), "item_id": rice["id"], "change": 5000, "reason": "Found"})
    assert desk.ravi.post("/api/stock/corrections", json=body).status_code == 409
    desk.ok("POST", "/api/stock/corrections", json={
        "id": str(uuid4()), "item_id": rice["id"], "change": -6000, "reason": "Sold"})
    assert desk.ravi.post("/api/stock/corrections", json=body).status_code == 204
    assert desk.stock()["Rice"] == 9000


def test_a_stock_count_cannot_hide_missing_goods(desk):
    rice = desk.item("Rice", 10000, opening=10000)
    count = str(uuid4())
    desk.ok("POST", "/api/counts", desk.ravi, json={"id": count, "name": "Shelf"})
    desk.ok("POST", f"/api/counts/{count}/entries", desk.ravi, json=[
        {"id": str(uuid4()), "item_id": rice["id"], "qty": 5000}])
    asked = ask(desk, desk.ravi.post(f"/api/counts/{count}/finish", json={}), {})
    assert "worth ₹500" in asked["text"]
    say(desk, asked)
    assert desk.ravi.post(f"/api/counts/{count}/finish", json={}).status_code == 204
    assert desk.stock()["Rice"] == 5000


def test_price_cuts_on_every_path(desk):
    rice = desk.item("Rice", 10000, wholesale_price=9000, wholesale_qty=12000)
    path = f"/api/items/{rice['id']}"
    assert desk.ravi.patch(path, json={"price": 8000, "name": "Rice"}).status_code == 204
    for body in ({"price": 5000}, {"wholesale_price": 100}, {"wholesale_price": 6000, "wholesale_qty": 1000}):
        assert "approval" in desk.ravi.patch(path, json=body).json(), body
    body = {"price": 5000}
    asked = ask(desk, desk.ravi.patch(path, json=body), body)
    assert asked["text"] == "Lower the price of Rice from ₹80 to ₹50"
    say(desk, asked)
    assert desk.ravi.patch(path, json=body).status_code == 204
    desk.ok("PATCH", path, json={"price": 8000})
    assert desk.ravi.patch(path, json=body).status_code == 409  # One yes, one use.

    file = b"Name,Selling price\nRice,40\n"
    reply = desk.ravi.post("/api/items/import?save=true", content=file)
    assert reply.status_code == 403 and "Rice" in reply.json()["detail"]
    assert desk.owner.post("/api/items/import?save=true", content=file).json()["saved"]


def test_price_cuts_of_a_style_a_batch_and_with_a_purchase(desk):
    shirt = desk.item("Shirt M", 100000, style="Shirt", size="M")
    body = {"style": "shirt", "price": 1000}
    assert ask(desk, desk.ravi.patch("/api/styles", json=body), body)["text"] == (
        "Lower the price of Shirt M from ₹1,000 to ₹10")
    supplier = desk.party("supplier", "Mills")
    syrup = desk.item("Syrup", 10000, tracks_batches=True)

    def buying(item, price, **more):
        return {"id": str(uuid4()), "supplier_id": supplier, "supplier_ref": str(uuid4())[:8],
                "supplier_date": TODAY, "total": 5000, "lines": [
                    {"item_id": item["id"], "qty": 1000, "price": 5000, "gst_bp": 0, "new_price": price, **more}]}

    cut = buying(shirt, 1000)
    asked = ask(desk, desk.ravi.post("/api/purchases", json=cut), cut)
    say(desk, asked)
    assert desk.ravi.post("/api/purchases", json=cut).status_code == 201
    assert desk.ravi.post("/api/purchases", json=buying(syrup, None, batch={"number": "B1"})).status_code == 201
    batch = desk.ok("GET", "/api/batches")[0]["id"]
    assert "approval" in desk.ravi.patch(f"/api/batches/{batch}", json={"price": 100}).json()
    assert desk.ravi.patch(f"/api/batches/{batch}", json={"price": 9000}).status_code == 204


def goods(bill, unpaid=0, **more):
    lines = [{key: value for key, value in line.items()} for line in bill["lines"]]
    return {"lines": lines, "party_id": bill["party_id"], "unpaid": unpaid, **more}


def plan(shop, bill, who, unpaid=0, **more):
    return shop.ok("POST", "/api/approvals", who, json={
        "id": str(uuid4()), "kind": "bill", "body": goods(bill, unpaid, **more)})


def flags(shop, bill):
    return shop.ok("GET", f"/api/bills/{bill['id']}")["flags"]


def test_a_discount_agreed_before_the_bill_is_not_a_bill_to_check(desk):
    desk.add("asha")
    asha = desk.sign_in("asha")
    rice = desk.item("Rice", 10000)
    bill = desk.bill((rice, 2000, 5000), who=asha)
    asked = plan(desk, bill, asha)
    assert asked["text"] == "Bill of ₹150; discount ₹50 (25%, the limit is 10%)"
    # Sent without waiting for the answer: kept, but marked.
    early = bill | {"approval_id": asked["id"]}
    assert desk.send(early, who=asha) == ["saved"]
    assert flags(desk, early) == ["Discount above the limit"]

    second = desk.bill((rice, 2000, 5000), who=asha)
    say(desk, asked)
    second["approval_id"] = asked["id"]
    assert desk.send(second, who=asha) == ["saved"]
    assert flags(desk, second) == []
    third = desk.bill((rice, 2000, 5000), who=asha, approval_id=asked["id"])
    desk.send(third, who=asha)
    assert flags(desk, third) == ["Discount above the limit"]


def test_the_own_limit_of_an_item_counts(desk):
    desk.add("asha")
    asha = desk.sign_in("asha")
    rice = desk.item("Rice", 10000, discount_limit=50)
    assert asha.post("/api/approvals", json={"id": str(uuid4()), "kind": "bill", "target": None, "note": "",
                                             "body": goods(desk.bill((rice, 2000, 5000), who=asha))}).status_code == 409
    asked = plan(desk, desk.bill((rice, 2000, 12000), who=asha), asha)
    assert asked["text"] == "Bill of ₹80; discount ₹120 (60%, the limit is 50%)"


def test_a_yes_is_for_these_goods_only(desk):
    desk.add("asha")
    asha = desk.sign_in("asha")
    rice, oil = desk.item("Rice", 10000), desk.item("Oil", 90000)
    asked = plan(desk, desk.bill((rice, 2000, 5000), who=asha), asha)
    say(desk, asked)
    other = desk.bill((oil, 1000, 60000), who=asha, approval_id=asked["id"])
    desk.send(other, who=asha)
    assert flags(desk, other) == ["Discount above the limit"]


def test_credit_above_the_limit_and_old_dues(desk):
    desk.add("asha")
    asha = desk.sign_in("asha")
    rice = desk.item("Rice", 10000)
    ram = desk.party("customer", "Ram", credit_limit=10000, credit_days=7)
    old = desk.bill((rice, 1000), party=ram, paid=[], at=datetime.now(UTC) - timedelta(days=30))
    desk.send(old)
    bill = desk.bill((rice, 3000), who=asha, party=ram, paid=[("cash", 10000)])
    asked = plan(desk, bill, asha, unpaid=20000)
    assert asked["text"] == (
        "Bill of ₹300 for Ram; ₹200 on credit, owes ₹100 already, the limit is ₹100; ₹100 is overdue")
    say(desk, asked)
    more = desk.bill((rice, 3000), who=asha, party=ram, paid=[], approval_id=asked["id"])
    desk.send(more, who=asha)  # Nothing is paid, so more goes on credit than was agreed.
    assert "Above the customer's credit limit" in flags(desk, more)
    bill["approval_id"] = asked["id"]
    desk.send(bill, who=asha)
    assert flags(desk, bill) == []


def test_free_goods_and_a_plan_that_needs_nothing(desk):
    desk.add("asha")
    asha = desk.sign_in("asha")
    rice = desk.item("Rice", 10000)
    bill = desk.bill((rice, 2000), who=asha)
    reply = asha.post("/api/approvals", json={"id": str(uuid4()), "kind": "bill", "body": goods(bill)})
    assert reply.status_code == 409
    bill["lines"][0]["free"] = 1000
    assert plan(desk, bill, asha)["text"] == "Bill of ₹200; free goods: 1 Rice"


# ---- Unusual activity ----


def test_who_did_what(desk):
    rice = desk.item("Dal", 10000, opening=20000)
    shift = str(uuid4())
    desk.ok("POST", "/api/shifts", desk.ravi, json={"id": shift, "opening": 100})
    bill = desk.sell((rice, 4000, 1000), who=desk.ravi)
    desk.ok("POST", "/api/returns", desk.ravi, json={
        "id": str(uuid4()), "bill_id": bill["id"], "lines": [{"line": 1, "qty": 4000}],
        "refunds": [{"method": "cash", "amount": 39000}]})
    desk.ok("POST", "/api/stock/corrections", desk.ravi, json={
        "id": str(uuid4()), "item_id": rice["id"], "change": -1500, "reason": "Torn"})
    desk.ok("PATCH", f"/api/items/{rice['id']}", desk.ravi, json={"price": 9000})
    desk.ok("POST", f"/api/shifts/{shift}/end", desk.ravi, json={"cash": 0})
    body = returning(desk) | {"note": ""}
    say(desk, ask(desk, desk.ravi.post("/api/returns", json=body), body), yes=False, note="No")
    expense = {"id": str(uuid4()), "method": "cash", "amount": 500, "category": "Tea"}
    desk.ok("POST", "/api/expenses", desk.maya, json=expense)
    desk.ok("POST", f"/api/expenses/{expense['id']}/cancel", desk.maya)

    found = desk.ok("GET", f"/api/reports/unusual?start={TODAY}&end={TODAY}")
    people = {row["name"]: row for row in found["people"]}
    ravi = people["Ravi"]
    assert {key: ravi[key] for key in ("bills", "sales", "discounts", "returns", "returned", "cash_refunds",
                                       "written_off", "price_cuts", "shifts", "short", "asked", "refused")} == {
        "bills": 1, "sales": 39000, "discounts": 1000, "returns": 1, "returned": 39000, "cash_refunds": 39000,
        "written_off": 13500, "price_cuts": 1, "shifts": 1, "short": -100, "asked": 1, "refused": 1}
    assert (people["Maya"]["cancelled"], people["Maya"]["cancelled_amount"]) == (1, 500)
    events = {row["kind"]: row for row in found["events"]}
    assert set(events) == {"discount", "return", "cancelled", "stock", "price", "short", "refused"}
    assert events["stock"]["text"] == "1.5 PCS Dal, Torn"
    assert events["price"]["text"] == "Dal, from ₹100 to ₹90"
    assert events["discount"]["document_id"] == bill["id"]


def test_the_list_stays_inside_one_shop_and_one_store(desk, other_shop):
    desk.sell((desk.item("Rice", 10000), 1000, 500))
    period = f"?start={TODAY}&end={TODAY}"
    assert other_shop.ok("GET", f"/api/reports/unusual{period}") == {"people": [], "events": []}
    second = desk.ok("POST", "/api/stores", json={"name": "Second"})["id"]
    desk.owner.headers["X-Store"] = second
    assert desk.ok("GET", f"/api/reports/unusual{period}")["events"] == []


def test_the_new_records_cannot_be_edited(admin):
    for table in ("approvals", "approval_steps"):
        with pytest.raises(Exception, match="cannot be edited"):
            admin.execute(f"DELETE FROM {table}")


def test_dues_that_were_let_go_are_listed(desk):
    ram = desk.party("customer", "Ram")
    desk.sell((desk.item("Rice", 10000), 8000), party=ram, paid=[])
    desk.ok("POST", f"/api/customers/{ram}/let-go", desk.maya, json={"id": str(uuid4()), "amount": 5000, "note": "Poor"})
    found = desk.ok("GET", f"/api/reports/unusual?start={TODAY}&end={TODAY}")
    assert [(row["by"], row["text"], row["amount"]) for row in found["events"]] == [("Maya", "Ram, Poor", 5000)]


def test_a_request_is_shown_to_its_customer_and_forgotten_with_them(desk, admin):
    ram = desk.party("customer", "Ram", phone="98110 11111")
    bill = desk.sell((desk.item("Rice", 10000), 8000), party=ram, party_name="Ram")
    body = {"id": str(uuid4()), "bill_id": bill["id"], "lines": [{"line": 1, "qty": 8000}],
            "refunds": [{"method": "cash", "amount": 80000}]}
    asked = ask(desk, desk.ravi.post("/api/returns", json=body), body, note="Ram waits")
    say(desk, asked, note="Fine, Ram")
    person = desk.ok("POST", "/api/privacy-person", json={"phone": "98110 11111", "name": "Ram"})
    (one,) = [part for part in person["sections"] if part["title"] == "Requests for an approval"]
    assert "to Ram" in one["rows"][0][1]
    admin.execute("UPDATE parties SET erase_on = current_date WHERE id = %s", (ram,))
    forget.run(os.environ["ADMIN_DATABASE_URL"])
    assert admin.execute(
        "SELECT a.text, a.note, s.note FROM approvals a JOIN approval_steps s ON s.approval_id = a.id WHERE a.id = %s",
        (asked["id"],)).fetchall() == [("Erased", "", "")]
