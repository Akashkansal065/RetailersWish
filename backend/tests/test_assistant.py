"""The assistant only looks, only at what the role allows, and never saves what it read."""

import json
from types import SimpleNamespace

import pytest
from test_permissions import staff_with

from app import assistant, bill_files
from app.core import today

JPEG = b"\xff\xd8\xff" + b"0" * 50


def reply(**more):
    return SimpleNamespace(usage=SimpleNamespace(input_tokens=10, output_tokens=5), stop_reason="end_turn", **more)


@pytest.fixture
def claude(monkeypatch):
    """Stands in for Anthropic. bill is what it reads, and tools is what it was given."""
    seen = SimpleNamespace(bill=None, tools=None, asked=None)

    def parse(**call):
        seen.asked = call
        return reply(parsed_output=seen.bill)

    def runner(**call):
        seen.asked, seen.tools = call, {tool.name: tool for tool in call["tools"]}
        return [reply(content=[SimpleNamespace(type="text", text="You sold ₹50.")])]
    fake = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(parse=parse, tool_runner=runner)))
    monkeypatch.setattr(assistant, "client", lambda caller: fake)
    return seen


def line(name, **more):
    return bill_files.ReadLine(**{
        "name": name, "hsn": None, "qty": 10, "free_qty": None, "rate_before_tax": 45.5, "discount_amount": None,
        "gst_percent": 18, "mrp": None, "batch": None, "expires": None, **more})


def test_off_until_the_owner_wants_it(shop, claude):
    assert shop.owner.post("/api/assistant", json={"text": "How are sales?"}).status_code == 409
    assert shop.owner.post("/api/purchases/read", content=JPEG).status_code == 409
    assert shop.ok("GET", "/api/assistant") == {"on": False, "ready": False}


def test_a_bill_fills_in_the_form(shop, claude):
    shop.ok("PUT", "/api/assistant", json={"on": True})
    soap = shop.item("Lux Soap 100g")
    shop.item("Rice")
    mehta = shop.party("supplier", "Mehta Traders", gstin="27ABCDE1234F1Z5")
    claude.bill = bill_files.ReadBill(
        is_a_bill=True, supplier_name="MEHTA TRADERS PVT", supplier_gstin="27abcde1234f1z5", number="A-7", day=str(today()),
        igst=False, total=537.0, unsure=[], lines=[line("LUX SOAP 100G"), line("Something new", expires="2027-03-31", batch="B1")])
    found = shop.ok("POST", "/api/purchases/read", content=JPEG)
    assert (found["supplier"]["id"], found["number"], found["total"]) == (mehta, "A-7", 53700)
    assert [(one["item_id"], one["qty"], one["price"], one["gst_bp"]) for one in found["lines"]] == [
        (soap["id"], 10000, 4550, 1800), (None, 10000, 4550, 1800)]
    assert found["lines"][1]["expires"] == "2027-03-31"
    assert shop.ok("GET", f"/api/purchases?start={today()}&end={today()}") == []  # Nothing was saved.
    assert shop.owner.post("/api/purchases/read", content=b"<html>").status_code == 422
    claude.bill = bill_files.ReadBill(is_a_bill=False, supplier_name=None, supplier_gstin=None, number=None, day=None,
                                     igst=False, total=None, unsure=[], lines=[])
    assert shop.owner.post("/api/purchases/read", content=JPEG).status_code == 422


def test_questions_reach_only_what_the_role_allows(shop, claude):
    shop.ok("PUT", "/api/assistant", json={"on": True})
    shop.party("customer", "Meena", phone="9811022222", opening=5000)
    shop.sell((shop.item("Soap", 5000, cost=3000, opening=5000), 1000))
    assert shop.ok("POST", "/api/assistant", json={"text": "How are sales?"})["answer"] == "You sold ₹50."
    assert set(claude.tools) == {
        "sales", "profit", "stock", "slow_stock", "who_owes", "expenses", "supplier_prices",
        "prepare_customer_payment", "prepare_supplier_payment", "prepare_expense"}
    person = staff_with(shop, "reports.assistant.view", "reports.sales.view")
    assert person.post("/api/assistant", json={"text": "What did goods cost?"}).status_code == 200
    assert set(claude.tools) == {"sales"}


def test_the_reports_speak_rupees_and_hide_phones(shop, claude, monkeypatch):
    shop.ok("PUT", "/api/assistant", json={"on": True})
    shop.party("customer", "Meena", phone="9811022222", opening=5000)
    shop.sell((shop.item("Soap", 5000), 2000))
    told = {}

    def runner(**call):
        tools = {tool.name: tool for tool in call["tools"]}
        day = str(today())
        told["sales"] = json.loads(tools["sales"].call({"start": day, "end": day, "by": "item"}))
        told["owes"] = tools["who_owes"].call({"kind": "customer"})
        told["wrong"] = tools["sales"].call({"start": "yesterday", "end": day, "by": "item"})
        for name, values in {"profit": {"start": day, "end": day, "by": "item"}, "stock": {"search": "soap"},
                             "slow_stock": {"days": 30}, "expenses": {"start": day, "end": day},
                             "supplier_prices": {"search": ""}}.items():
            assert "rows" in json.loads(tools[name].call(values)), name
        return [reply(content=[SimpleNamespace(type="text", text="ok")])]
    fake = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(tool_runner=runner)))
    monkeypatch.setattr(assistant, "client", lambda caller: fake)
    shop.ok("POST", "/api/assistant", json={"text": "Tell me"})
    assert told["sales"]["rows"] == [{"label": "Soap", "unit": "PCS", "qty": 2.0, "total": 100.0}]
    assert "Meena" in told["owes"] and "9811022222" not in told["owes"] and "YYYY-MM-DD" in told["wrong"]


def test_a_payment_is_prepared_and_a_person_saves_it(shop, claude, monkeypatch):
    shop.ok("PUT", "/api/assistant", json={"on": True})
    ramesh = shop.party("customer", "Ramesh Kumar", phone="9811022222", opening=100000)
    shop.party("customer", "Suresh Jain", city="Pune")
    shop.party("customer", "Suresh Shah", city="Nashik", phone="9811033333")
    told = {}

    def runner(**call):
        tools = {tool.name: tool for tool in call["tools"]}
        told["done"] = tools["prepare_customer_payment"].call({"customer": "ramesh", "amount": 500, "method": "cash"})
        tools["prepare_customer_payment"].call({"customer": "Ramesh Kumar", "amount": 500.0, "method": "cash"})  # Once more, by mistake.
        told["who"] = tools["prepare_customer_payment"].call({"customer": "suresh", "amount": 500, "method": "cash"})
        told["nobody"] = tools["prepare_supplier_payment"].call({"supplier": "Ramesh", "amount": 500, "method": "upi"})
        told["later"] = tools["prepare_expense"].call({"category": "Rent", "amount": 500, "method": "upi", "day": "2099-01-01"})
        tools["prepare_expense"].call({"category": "Tea", "amount": 45.5, "method": "cash"})
        return [reply(content=[SimpleNamespace(type="tool_use", name="prepare_expense"), SimpleNamespace(type="text", text="Press Save.")])]
    monkeypatch.setattr(assistant, "client", lambda caller: SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(tool_runner=runner))))
    answer = shop.ok("POST", "/api/assistant", json={"text": "Ramesh paid 500 in cash"})
    payment, tea = answer["prepared"]
    assert (payment["kind"], payment["party_id"], payment["amount"], payment["day"]) == ("customer", ramesh, 50000, str(today()))
    assert (tea["kind"], tea["name"], tea["amount"]) == ("expense", "Tea", 4550) and answer["looked_at"] == []
    assert "not saved" in told["done"] and "Suresh Jain, Pune; Suresh Shah, Nashik" in told["who"] and "9811033333" not in told["who"]
    assert "Nobody" in told["nobody"] and "future" in told["later"]
    balance = lambda: shop.ok("GET", f"/api/customers/{ramesh}")["balance"]
    assert balance() == 100000  # Nothing happened yet.
    for _ in range(2):  # Pressed twice, saved once.
        shop.ok("POST", f"/api/customers/{ramesh}/payments", json={"id": payment["id"], "amount": 50000, "method": "cash", "day": payment["day"], "note": ""})
    assert balance() == 50000


def test_a_shop_has_only_so_many_questions_a_day(shop, claude, admin):
    shop.ok("PUT", "/api/assistant", json={"on": True})
    me = shop.ok("GET", "/api/me")
    admin.execute("INSERT INTO assistant_uses (business_id, kind, user_id) SELECT %s, 'question', %s FROM generate_series(1, 50)",
                  (me["business_id"], me["id"]))
    assert shop.owner.post("/api/assistant", json={"text": "One more?"}).status_code == 429
