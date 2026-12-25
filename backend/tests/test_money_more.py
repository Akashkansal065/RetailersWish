"""Cheques, a second bank account, setting dues off, limits for expenses, and dates of equipment."""

from datetime import timedelta
from uuid import uuid4

import pytest
from test_accounts import balance

from app.core import today


@pytest.fixture
def meena(shop):
    party = shop.party("customer", "Meena")
    shop.sell((shop.item("Fan", price=100000), 2000), party=party, paid=[])
    return party


def cheque(shop, party, amount=150000, days=0):
    body = {"id": str(uuid4()), "party_id": party, "number": "000123", "bank": "SBI", "day": f"{today() + timedelta(days=days)}", "amount": amount}
    for _ in range(2):
        shop.ok("POST", "/api/cheques", json=body)
    return f"/api/cheques/{body['id']}"


def test_a_cheque_pays_when_it_goes_to_the_bank_and_comes_back_when_it_bounces(shop, meena):
    path = cheque(shop, meena)
    assert (shop.balance("customer", meena), balance(shop, "bank")) == (200000, 0)
    for _ in range(2):
        shop.ok("POST", path + "/banked", json={})
    assert (shop.balance("customer", meena), balance(shop, "bank")) == (50000, 150000)
    entry = path.rsplit("/", 1)[1]
    assert shop.owner.post(f"/api/customers/{meena}/payments/{entry}/cancel").status_code == 409
    for _ in range(2):
        shop.ok("POST", path + "/bounced", json={"charge": 35000})
    assert (shop.balance("customer", meena), balance(shop, "bank")) == (235000, 0)
    assert (balance(shop, "let_go"), balance(shop, "clearing")) == (-35000, 0)
    assert shop.owner.post(path + "/cancel").status_code == 409
    assert shop.ok("GET", "/api/cheques")[0]["state"] == "bounced"


def test_a_cheque_for_a_later_day_waits(shop, meena):
    path = cheque(shop, meena, days=5)
    assert shop.owner.post(path + "/banked", json={}).status_code == 409
    assert shop.balance("customer", meena) == 200000
    shop.ok("POST", path + "/cancel")
    assert shop.owner.post(path + "/banked", json={}).status_code == 409


def test_a_cheque_to_a_supplier(shop):
    supplier = shop.party("supplier", "Mehta", opening=80000)
    path = cheque(shop, supplier, 80000)
    shop.ok("POST", path + "/banked", json={})
    assert (shop.balance("supplier", supplier), balance(shop, "bank"), balance(shop, "clearing")) == (0, -80000, 0)
    assert shop.owner.post(path + "/bounced", json={"charge": 100}).status_code == 422
    shop.ok("POST", path + "/bounced", json={})
    assert (shop.balance("supplier", supplier), balance(shop, "bank")) == (80000, 0)


def second_bank(shop):
    account = str(uuid4())
    shop.ok("POST", "/api/accounts", json={"id": account, "name": "HDFC", "group": "bank"})
    return account


def test_payments_through_a_second_bank_account(shop, meena):
    hdfc = second_bank(shop)
    assert shop.ok("GET", "/api/me")["banks"] == [{"id": hdfc, "name": "HDFC"}]
    path = f"/api/customers/{meena}/payments"
    paid = {"id": str(uuid4()), "method": "bank", "amount": 60000, "account": hdfc}
    shop.ok("POST", path, json=paid)
    shop.ok("POST", "/api/expenses", json={"id": str(uuid4()), "method": "upi", "amount": 10000, "category": "Tea", "account": hdfc})
    assert shop.owner.post(path, json={**paid, "id": str(uuid4()), "method": "cash"}).status_code == 422
    assert shop.owner.post(path, json={**paid, "id": str(uuid4()), "account": str(uuid4())}).status_code == 404
    assert (balance(shop, hdfc), balance(shop, "bank"), balance(shop, "upi"), balance(shop, "clearing")) == (50000, 0, 0, 0)
    # The statement of that bank finds it, and the main bank does not ask for it.
    line = {"day": f"{today()}", "text": "NEFT MEENA", "amount": 60000}
    shop.ok("POST", "/api/bank/lines", json={"account": hdfc, "lines": [line, {**line, "text": "NEFT ASHA", "amount": 70000}]})
    assert shop.ok("POST", f"/api/bank/match?account={hdfc}")["matched"] == 1
    assert shop.ok("GET", "/api/bank")["entries"] == []
    [waiting] = shop.ok("GET", f"/api/bank?account={hdfc}")["waiting"]
    shop.ok("POST", f"/api/bank/lines/{waiting['id']}/payment", json={"id": str(uuid4()), "party_id": meena})
    assert (shop.balance("customer", meena), balance(shop, hdfc)) == (70000, 120000)
    shop.ok("POST", f"{path}/{paid['id']}/cancel")
    assert (balance(shop, hdfc), balance(shop, "bank"), balance(shop, "clearing")) == (60000, 0, 0)


def test_a_cheque_into_a_second_bank_account(shop, meena):
    hdfc, path = second_bank(shop), cheque(shop, meena)
    shop.ok("POST", path + "/banked", json={"account": hdfc})
    assert balance(shop, hdfc) == 150000
    shop.ok("POST", path + "/bounced", json={})
    assert (balance(shop, hdfc), balance(shop, "bank")) == (0, 0)


def test_dues_of_the_same_person_are_set_off(shop, meena):
    supplier = shop.party("supplier", "Meena Traders", opening=50000)
    path = f"/api/customers/{meena}"
    entry = {"id": str(uuid4())}
    assert shop.owner.post(path + "/set-off", json=entry).status_code == 409
    shop.ok("PUT", path + "/same-as", json={"supplier_id": supplier})
    assert shop.owner.put(f"/api/customers/{shop.party('customer', 'Asha')}/same-as", json={"supplier_id": supplier}).status_code == 409
    assert shop.ok("GET", path)["other"]["balance"] == 50000
    for _ in range(2):
        shop.ok("POST", path + "/set-off", json=entry)
    assert (shop.balance("customer", meena), shop.balance("supplier", supplier)) == (150000, 0)
    assert (balance(shop, "customers"), balance(shop, "suppliers"), balance(shop, "clearing")) == (150000, 0, 0)
    [other] = [one for one in shop.ok("GET", f"/api/suppliers/{supplier}")["entries"] if one["kind"] == "set_off"]
    assert shop.owner.post(f"/api/suppliers/{supplier}/payments/{other['id']}/cancel").status_code == 409
    for _ in range(2):
        shop.ok("POST", f"{path}/payments/{entry['id']}/cancel")
    assert (shop.balance("customer", meena), shop.balance("supplier", supplier), balance(shop, "clearing")) == (200000, 50000, 0)


def test_a_limit_for_expenses_counts_the_month(shop):
    limit = {"id": str(uuid4()), "category": "Tea", "amount": 50000}
    shop.ok("POST", "/api/expense-limits", json=limit)
    shop.ok("POST", "/api/expenses", json={"id": str(uuid4()), "method": "cash", "amount": 30000, "category": "tea"})
    assert [(one["amount"], one["spent"]) for one in shop.ok("GET", "/api/expense-limits")] == [(50000, 30000)]
    shop.ok("DELETE", f"/api/expense-limits/{limit['id']}")


def test_dates_of_equipment_are_on_the_list(shop):
    asset = {"id": str(uuid4()), "name": "Fridge", "bought": f"{today()}", "cost": 5000000, "method": "line", "months": 60, "starts": f"{today()}"}
    shop.ok("POST", "/api/assets", json=asset)
    shop.ok("PATCH", f"/api/assets/{asset['id']}/dates", json={"service_on": f"{today() + timedelta(days=10)}",
                                                                 "warranty_until": f"{today() - timedelta(days=1)}"})
    assert [(one["of"], one["what"], one["name"]) for one in shop.ok("GET", "/api/licences")] == [("equipment", "Service", "Fridge")]


def test_a_collected_cheque_for_a_later_day_goes_to_the_register(shop, meena):
    beat = str(uuid4())
    shop.ok("PATCH", "/api/business", json={"distributor": True})
    shop.ok("POST", "/api/beats", json={"id": beat, "name": "North"})
    shop.ok("PATCH", f"/api/customers/{meena}", json={"beat_id": beat})
    collected = {"id": str(uuid4()), "party_id": meena, "method": "cheque", "amount": 50000, "reference": "777", "cheque_date": f"{today() + timedelta(days=9)}"}
    shop.ok("POST", "/api/field/collections", json=collected)
    shop.ok("POST", f"/api/collections/{collected['id']}/end", json={"kind": "received"})
    assert shop.balance("customer", meena) == 200000
    assert [(one["number"], one["state"]) for one in shop.ok("GET", "/api/cheques")] == [("777", "waiting")]
