"""What was improved after trying the app with a large shop: sums of finished months, and what a counter downloads."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.accounts import EARLIER, month_after
from app.core import today


def ago(days):
    return datetime.now(UTC) - timedelta(days=days)


def months_kept(admin, shop):
    return dict(admin.execute(
        "SELECT m.month, m.amounts FROM account_months m JOIN businesses b ON b.id = m.business_id WHERE b.code = %s", (shop.code,)).fetchall())


def balance(shop, code, **asked):
    return next(one["balance"] for one in shop.ok("GET", "/api/accounts", params=asked)["accounts"] if one["code"] == code)


@pytest.fixture
def old_shop(shop, admin):
    """Opened half a year ago."""
    admin.execute("UPDATE businesses SET created_at = now() - interval '180 days' WHERE code = %s", (shop.code,))
    return shop


def test_sums_of_finished_months_are_kept_until_something_comes_in_for_them(old_shop, admin):
    shop = old_shop
    soap = shop.item("Soap", 10000, opening=1_000_000, cost=6000)
    shop.sell((soap, 1000), at=ago(100))
    shop.sell((soap, 1000), at=ago(65))
    assert balance(shop, "sales") == -20000
    kept = months_kept(admin, shop)
    old, later = ((today() - timedelta(days=days)).replace(day=1) for days in (100, 65))
    assert kept[old] == {"sales": -10000, "cash": 10000, "clearing": 0} and EARLIER in kept
    assert month_after(max(kept)) <= today().replace(day=1)  # never the month that still runs
    # A bill that arrives late takes away only the sums of its own month.
    shop.sell((soap, 2000), at=ago(100))
    left = months_kept(admin, shop)
    assert old not in left and later in left
    assert balance(shop, "sales") == -40000
    # One from before the shop was opened here goes to what was before everything.
    supplier = shop.party("supplier", "Laxmi", opening=5000)
    shop.ok("POST", f"/api/suppliers/{supplier}/payments", json={
        "id": str(uuid4()), "amount": 3000, "method": "bank", "day": str(today() - timedelta(days=240))})
    assert EARLIER not in months_kept(admin, shop)
    assert balance(shop, "bank") == -3000
    assert balance(shop, "bank", day=str(today() - timedelta(days=150))) == -3000
    # A day inside a month is the finished months and a part.
    assert balance(shop, "sales", day=str(today() - timedelta(days=90))) == -30000


def test_the_cost_of_the_first_stock_may_become_known_later(old_shop):
    shop = old_shop
    soap = shop.item("Soap", 10000, opening=10_000)
    assert balance(shop, "opening_stock") == 0
    shop.ok("PATCH", f"/api/items/{soap['id']}", json={"cost": 6000})
    assert (balance(shop, "opening_stock"), balance(shop, "opening")) == (60000, -60000)


def test_a_reversal_of_credit_can_be_taken_back(old_shop, admin):
    shop = old_shop
    shop.regular_gst()
    month = (today() - timedelta(days=65)).replace(day=1)
    assert balance(shop, "in_cgst") == 0
    wrong = str(uuid4())
    shop.ok("POST", "/api/credit-reversals", json={"id": wrong, "day": str(month), "cgst": 500, "sgst": 500, "igst": 0, "note": "Own use"})
    assert balance(shop, "in_cgst") == -500 and months_kept(admin, shop)[month]["in_cgst"] == -500
    shop.ok("DELETE", f"/api/credit-reversals/{wrong}")
    assert balance(shop, "in_cgst") == 0


def test_sums_are_not_kept_while_an_old_row_is_being_saved(old_shop, admin):
    shop = old_shop
    business = admin.execute("SELECT id FROM businesses WHERE code = %s", (shop.code,)).fetchone()[0]
    with admin.transaction():
        admin.execute("SELECT pg_advisory_xact_lock_shared(hashtextextended(%s, 0))", (f"{business}:account months",))
        assert balance(shop, "sales") == 0
    assert not months_kept(admin, shop)
    assert balance(shop, "sales") == 0
    assert months_kept(admin, shop)


def test_a_counter_downloads_only_what_changed(shop):
    soap = shop.item("Soap", opening=5000, cost=4000)
    shop.party("customer", "Asha")
    shop.sell((soap, 1000))
    path = f"/api/counter-data?code={shop.counter}"
    old = shop.ok("GET", path)  # A page that was open before the update asks like this.
    assert old["items"][0]["stock"] == 4000

    def ask(items="", customers=""):
        return shop.ok("GET", f"{path}&items_mark={items}&customers_mark={customers}")
    first = ask()
    [row] = first["items"]["rows"]
    assert row | {field: values[0] for field, values in first["items"]["now"].items()} == old["items"][0]
    marks = first["items"]["mark"], first["customers"]["mark"]
    shop.sell((soap, 1000))
    again = ask(*marks)
    assert again["items"]["rows"] is None and again["customers"]["rows"] is None
    assert again["items"]["now"]["stock"] == [3000]
    shop.ok("PATCH", f"/api/items/{soap['id']}", json={"price": 12000})
    changed = ask(*marks)
    assert changed["items"]["rows"][0]["price"] == 12000 and changed["customers"]["rows"] is None


def test_a_large_bill_to_another_state_and_its_return_stay_in_one_section(shop):
    shop.regular_gst()
    phone = shop.item("Phone", 6_000_000, 1800, opening=10_000)
    bill = shop.sell((phone, 2000), place="29", interstate=True)
    shop.ok("POST", "/api/returns", json={
        "id": str(uuid4()), "bill_id": bill["id"], "lines": [{"line": 1, "qty": 1000}], "refunds": [{"method": "cash", "amount": 6_000_000}]})
    report = shop.ok("GET", f"/api/reports/gst?start={today()}&end={today()}")
    assert [len(report[part]) for part in ("b2c_large", "b2c_large_returns", "b2c")] == [1, 1, 0]


def test_cashiers_side_by_side(shop):
    soap = shop.item("Soap", 10000, opening=1_000_000)
    for name in ("ravi", "meena"):
        shop.add(name, "Manager")
    ravi, meena = shop.sign_in("ravi"), shop.sign_in("meena")
    for person, off in ((ravi, 500), (meena, 5000)):
        bills = [shop.sell((soap, 1000, off if number < 5 else 0), who=person) for number in range(10)]
        for bill in bills[: 1 if person is ravi else 6]:
            shop.ok("POST", "/api/returns", person, json={"id": str(uuid4()), "bill_id": bill["id"], "lines": [{"line": 1, "qty": 1000}],
                                                          "refunds": [{"method": "cash", "amount": bill["total"]}]})
    period = f"start={today()}&end={today()}"
    found = {row["name"]: row for row in shop.ok("GET", f"/api/reports/cashiers?{period}")}
    assert (found["Ravi"]["bills"], found["Ravi"]["discount"], found["Ravi"]["same_day"], found["Ravi"]["odd"]) == (10, 2500, 1, [])
    assert found["Meena"] | {"bills": 10, "sales": 75000, "discount": 25000, "discounted": 5, "returns": 6, "same_day": 6,
                             "odd": ["discount", "returned", "same_day"], "drawer": None} == found["Meena"]
    behind = shop.ok("GET", f"/api/reports/cashiers/{found['Meena']['id']}?{period}")
    assert len(behind) == 11 and sum(one["same_day"] for one in behind) == 6 and sum(one["discount"] for one in behind) == 25000
    # Cash that is missing at the end of a shift.
    shift = str(uuid4())
    shop.ok("POST", "/api/shifts", ravi, json={"id": shift, "opening": 1000})
    shop.sell((soap, 1000), who=ravi)
    shop.ok("POST", f"/api/shifts/{shift}/end", ravi, json={"cash": 10500})
    found = {row["name"]: row for row in shop.ok("GET", f"/api/reports/cashiers?{period}")}
    assert (found["Ravi"]["drawer"], found["Meena"]["drawer"]) == (-500, None)
    # Offers of the shop are not the cashier's doing, and a person alone is never odd.
    assert "below_cost" in found["Ravi"]
