"""Equipment that loses value, rules for the bank statement, and statements for customers."""

from datetime import date
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import assets, jobs
from app.core import today


def months_back(count):
    day = today().replace(day=1)
    for _ in range(count):
        day = date(day.year - (day.month == 1), (day.month - 2) % 12 + 1, 1)
    return day


def add(shop, **more):
    body = {"id": str(uuid4()), "name": "Fridge", "bought": str(months_back(3)), "starts": str(months_back(3)), "cost": 100000,
            "method": "line", "months": 12, "scrap": 10000, "paid_by": "bank", **more}
    return body, shop.owner.post("/api/assets", json=body)


def run(admin, shop):
    business = shop.ok("GET", "/api/business")["id"]
    admin.row_factory = psycopg.rows.dict_row
    with admin.transaction():
        owner = admin.execute("SELECT id FROM users WHERE business_id = %s LIMIT 1", (business,)).fetchone()["id"]
        return assets.lose_value(jobs.caller_for(admin, business, owner))


def balances(shop):
    return {one["code"]: one["balance"] for one in shop.ok("GET", "/api/accounts")["accounts"]}


def test_equal_amounts_every_month(shop, admin):
    body, reply = add(shop)
    assert reply.status_code == 204
    assert (run(admin, shop), run(admin, shop)) == (3, 0)
    assert (balances(shop)["equipment"], balances(shop)["depreciation"], balances(shop)["bank"]) == (77500, 22500, -100000)
    shop.ok("POST", f"/api/assets/{body['id']}/gone", json={"day": str(today()), "amount": 80000})
    now = balances(shop)
    assert (now["equipment"], now["other_income"], now["bank"]) == (0, -2500, -20000)
    assert run(admin, shop) == 0
    assert shop.ok("GET", "/api/assets")[0]["ended"] == str(today())


def test_the_last_month_takes_what_is_left():
    asset = {"method": "line", "months": 7, "cost": 100, "lost_before": 0, "scrap": 0, "starts": date(2026, 1, 1)}
    worth, month = 100, date(2026, 1, 1)
    for _ in range(7):
        worth -= assets.loss_of(asset, month, worth, 0)
        month = assets.next_month(month)
    assert worth == 0


def test_a_falling_value():
    asset = {"method": "falling", "rate_bp": 1500, "scrap": 0, "cost": 0, "lost_before": 0, "starts": date(2026, 4, 1)}
    assert assets.loss_of(asset, date(2026, 5, 1), 98750, 100000) == 1250
    assert assets.loss_of(asset, date(2026, 5, 1), 100, 100000) == 100


@pytest.mark.parametrize("wrong", [{"months": None}, {"scrap": 100001}, {"rate_bp": 10}, {"starts": "2020-01-01"}])
def test_wrong_equipment(shop, wrong):
    assert add(shop, **wrong)[1].status_code == 422


def test_rules_for_the_bank_statement(shop):
    rule = {"id": str(uuid4()), "words": "sms charges", "money_in": False, "account": "bank_charges", "note": "SMS"}
    shop.ok("POST", "/api/bank/rules", json=rule)
    assert shop.owner.post("/api/bank/rules", json={**rule, "id": str(uuid4()), "account": "customers"}).status_code == 422
    day = str(today())
    shop.ok("POST", "/api/bank/lines", json={"lines": [
        {"day": day, "text": "CHARGES FOR SMS ALERT", "amount": -1770}, {"day": day, "text": "SMS CHARGES back", "amount": 1770},
        {"day": day, "text": "UPI/123", "amount": 500}]})
    waiting = {one["text"]: one["rule"] for one in shop.ok("GET", "/api/bank")["waiting"]}
    assert waiting["CHARGES FOR SMS ALERT"]["account"] == "bank_charges" and waiting["UPI/123"] is None and waiting["SMS CHARGES back"] is None
    assert shop.ok("POST", "/api/bank/match") == {"matched": 0, "written": 1}
    assert shop.ok("POST", "/api/bank/match") == {"matched": 0, "written": 0}
    assert balances(shop)["bank_charges"] == 1770
    shop.ok("DELETE", f"/api/bank/rules/{rule['id']}")


def test_a_statement_opens_without_signing_in(shop, admin):
    meena = shop.party("customer", "Meena", opening=5000)
    shop.sell((shop.item("Soap", 10000), 1000), party=meena, paid=[])
    token = shop.ok("POST", f"/api/customers/{meena}/statement-link")["token"]
    visitor = TestClient(shop.app)
    found = visitor.get(f"/api/statement-link/{token}").json()
    assert (found["name"], found["opening"] + sum(one["amount"] for one in found["entries"])) == ("Meena", 15000)
    assert visitor.get("/api/statement-link/wrong").status_code == 404
    shop.ok("PATCH", f"/api/customers/{meena}", json={"active": False})
    assert visitor.get(f"/api/statement-link/{token}").status_code == 404


def test_one_shop_cannot_reach_the_equipment_of_another(shop, other_shop):
    body, _ = add(shop)
    assert other_shop.ok("GET", "/api/assets") == []
    assert other_shop.owner.post(f"/api/assets/{body['id']}/gone", json={"day": str(today())}).status_code == 404
