"""Income tax on salaries and the lists for the returns."""

from uuid import uuid4

import pytest
from test_accounts import balance

from app.pay_returns import yearly_tax


@pytest.mark.parametrize(("income", "tax"), [
    (1_275_000, 0),          # The rebate leaves nothing to pay.
    (1_285_000, 10_400),     # Never more than what is above the limit, and then the cess.
    (1_675_000, 124_800),    # 20,000 + 40,000 + 60,000, and 4% more.
    (3_075_000, 499_200),    # 300,000 up to 24 lakh, 30% of 6 lakh, and 4% more.
])
def test_the_new_regime(income, tax):
    assert yearly_tax(income) == tax


def hire(shop, name, **pay):
    one = str(uuid4())
    shop.ok("POST", "/api/employees", json={
        "id": one, "name": name, "joined": "2026-04-01", "store_id": shop.ok("GET", "/api/stores")[0]["id"]})
    shop.ok("POST", f"/api/employees/{one}/pay", json={
        "id": str(uuid4()), "starts": "2026-04-01", "pay_type": "monthly", "amount": 2_000_000, **pay})
    return one


def test_tax_is_taken_off_and_owed(shop):
    ravi = hire(shop, "Ravi  Kumar", pf=True, esi=True, tds=50_000)
    shop.ok("PATCH", f"/api/employees/{ravi}/numbers", json={"uan": "100200300400", "pan": "abcde1234f"})
    assert shop.owner.patch(f"/api/employees/{ravi}/numbers", json={"pan": "12"}).status_code == 422
    row = shop.ok("GET", "/api/salaries?month=2026-11")["people"][0]
    assert (row["gross"], row["tds"], row["wages"]) == (2_000_000, 50_000, 2_000_000)
    shop.ok("POST", "/api/payslips", json={"month": "2026-11", "slips": [
        {"id": str(uuid4()), "employee_id": ravi, "net": row["net"]}]})
    assert row["net"] == 2_000_000 - row["pf"] - row["esi"] - 50_000
    assert balance(shop, "tds_due") == -50_000
    found = shop.ok("GET", "/api/pay-returns?month=2026-11")
    assert found["ecr"] == "100200300400#~#RAVI KUMAR#~#20000#~#20000#~#20000#~#20000#~#2400#~#1666#~#734#~#0#~#0"
    assert found["tax"] == [{"pan": "ABCDE1234F", "name": "Ravi  Kumar", "gross": 2_000_000, "tds": 50_000}]
    assert found["esi"][0]["wages"] == 2_000_000 and found["gaps"] == ["Ravi  Kumar has no ESI number"]
    slip = shop.ok("GET", "/api/salaries?month=2026-11")["people"][0]["payslip"]["id"]
    shop.ok("POST", f"/api/payslips/{slip}/cancel")
    assert balance(shop, "tds_due") == 0
    assert sum(a["balance"] for a in shop.ok("GET", "/api/accounts")["accounts"]) == 0


def test_the_estimate_spreads_what_is_left(shop):
    found = shop.ok("GET", f"/api/employees/{hire(shop, 'Asha', amount=20_000_000)}/tax")
    assert found["months_left"] >= 1 and found["income"] == 20_000_000 * found["months_left"]
    assert found["monthly"] * found["months_left"] >= found["tax"]
