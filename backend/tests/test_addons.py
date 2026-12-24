from datetime import date
from uuid import uuid4

import pytest
from conftest import PASSWORD
from test_subscriptions import (  # noqa: F401 (pytest finds its fixtures here)
    day,
    pay,
    pay_page,
    plans,
    put_on,
    shop_id,
)

from app import billing
from app.core import today


@pytest.fixture
def addons(panel):
    """Accounts to open a tab, and room for people and stores."""
    end = uuid4().hex[:6]

    def make(name, **more):
        return panel.ok("POST", "/api/addons", json={"name": f"{name} {end}", **more})["id"]

    return {
        "accounts": make("Accounts", price_month=10_000, price_year=100_000, tabs=["money.accounts"]),
        "person": make("Person", price_month=5_000, users=1),
        "store": make("Store", price_year=300_000, stores=1),
    }


def subscribe(panel, shop, plan, months=1, **more):
    """A paid subscription that started today."""
    panel.ok("POST", f"/api/shops/{shop_id(shop)}/payments", json={
        "id": str(uuid4()), "plan_id": plan, "months": months, "amount": 100_000, "method": "upi", **more})


@pytest.fixture
def paying(shop, panel, plans):  # noqa: F811
    put_on(panel, shop, plans[0], day(-1))
    subscribe(panel, shop, plans[0])
    return shop


def new_person(shop, name):
    return shop.owner.post("/api/users", json={
        "username": name, "name": name, "role_id": shop.role("Cashier"), "password": PASSWORD})


def buy(shop, links, **choice):
    offer = shop.ok("POST", "/api/subscription/quote", json=choice)
    shop.ok("POST", "/api/subscription/pay", json=choice)
    link = pay(links)
    assert link["amount"] == offer["amount"]
    assert shop.ok("POST", "/api/subscription/check") == {"paid": 1}
    return offer


def refusal(shop, **choice):
    reply = shop.owner.post("/api/subscription/quote", json=choice)
    assert reply.status_code >= 400, reply.text
    return reply.status_code, reply.json()["detail"]


def mine(shop, addon):
    return next(one for one in shop.ok("GET", "/api/subscription")["addons"] if one["id"] == addon)


def test_the_price_until_the_last_day(monkeypatch):
    monkeypatch.setattr(billing, "today", lambda: date(2027, 1, 1))
    both = {"price_month": 10_000, "price_year": 73_000}
    only_year = {"price_month": None, "price_year": 73_000}
    end = date(2027, 1, 10)  # 10 days
    assert billing.price_until(both, end, by_year=True) == 2_000
    assert billing.price_until(both, end, by_year=False) == 3_300  # 32.88 rupees
    assert billing.price_until(only_year, end, by_year=False) == 2_000
    assert billing.price_until({"price_month": 100, "price_year": None}, end, by_year=True) == 100


def test_buying_a_plan_with_addons(paying, panel, plans, addons, pay_page):  # noqa: F811
    assert paying.owner.get("/api/accounts").status_code == 402
    end = date.fromisoformat(paying.ok("GET", "/api/subscription")["ends_on"])
    offer = buy(paying, pay_page, plan_id=plans[0], months=1, addons={addons["accounts"]: 1, addons["person"]: 2})
    assert offer["amount"] == 50_000 + 10_000 + 2 * 5_000
    # The days that are left are worth less now, because a month costs 700 and not 500 rupees.
    left = billing.days_left(end) * 500 // 700
    assert offer["ends_on"] == str(billing.add_months(date.fromordinal(today().toordinal() + left - 1), 1))
    now = paying.ok("GET", "/api/subscription")
    assert (now["ends_on"], now["max_users"], now["missing"]) == (offer["ends_on"], 4, ["Profit and loss, balance sheet"])
    assert paying.ok("GET", "/api/accounts") and "accounts" in paying.ok("GET", "/api/permissions")["money"]["tabs"]
    assert [new_person(paying, name).status_code for name in ("a1", "a2", "a3", "a4")] == [201, 201, 201, 402]
    text = now["payments"][0]["invoice"]["text"]
    assert "plan, 1 month, with Accounts" in text and "2 × Person" in text


def test_buying_more_in_the_middle(paying, addons, pay_page):  # noqa: F811
    before = paying.ok("GET", "/api/subscription")
    days = before["days_left"]
    offer = buy(paying, pay_page, addons={addons["person"]: 3})
    assert offer == {"amount": 3 * -(-5_000 * 12 * days // 36_500) * 100, "ends_on": before["ends_on"]}
    now = paying.ok("GET", "/api/subscription")
    assert (now["ends_on"], now["max_users"]) == (before["ends_on"], 5)
    assert now["payments"][0]["months"] is None and "add-ons to the" in now["payments"][0]["invoice"]["text"]
    buy(paying, pay_page, addons={addons["person"]: 1})
    assert mine(paying, addons["person"])["paid"] == 4


def test_a_late_payment_does_not_buy_a_year_for_a_few_days(paying, panel, plans, addons, pay_page):  # noqa: F811
    put_on(panel, paying, plans[0], day(1))
    paying.ok("POST", "/api/subscription/pay", json={"addons": {addons["person"]: 10}})  # for 2 days
    subscribe(panel, paying, plans[0], months=12)
    left = paying.ok("GET", "/api/subscription")["days_left"]
    pay(pay_page)
    assert paying.ok("POST", "/api/subscription/check") == {"paid": 1}
    now = paying.ok("GET", "/api/subscription")
    # A month costs 500 rupees before and 1000 after.
    assert (now["max_users"], now["days_left"]) == (12, (left * 500 + 2 * 500) // 1000)


def test_renewing_without_an_addon(paying, plans, addons, pay_page):  # noqa: F811
    buy(paying, pay_page, addons={addons["accounts"]: 1, addons["person"]: 1})
    for name in ("a1", "a2"):
        assert new_person(paying, name).status_code == 201
    status, why = refusal(paying, plan_id=plans[0], months=1)
    assert status == 409 and "room for 2 people" in why
    buy(paying, pay_page, plan_id=plans[0], months=1, addons={addons["person"]: 1})
    now = paying.ok("GET", "/api/subscription")
    assert now["max_users"] == 3 and mine(paying, addons["accounts"])["paid"] == 0
    assert paying.owner.get("/api/accounts").status_code == 402


def test_what_cannot_be_bought(paying, panel, plans, addons):  # noqa: F811
    person, accounts = addons["person"], addons["accounts"]
    assert "already includes" in refusal(paying, plan_id=plans[1], months=1, addons={person: 1})[1]
    assert "only once" in refusal(paying, addons={accounts: 2})[1]
    assert "only sold by the year" in refusal(paying, plan_id=plans[0], months=1, addons={addons["store"]: 1})[1]
    assert paying.ok("POST", "/api/subscription/quote", json={
        "plan_id": plans[0], "months": 12, "addons": {addons["store"]: 1, person: 1}})["amount"] == 500_000 + 300_000 + 60_000
    assert refusal(paying, addons={str(uuid4()): 1})[0] == 404
    assert [refusal(paying, **bad)[0] for bad in ({}, {"months": 1}, {"addons": {person: 0}}, {"addons": {person: -1}})] == [422] * 4
    put_on(panel, paying, plans[0], day(5), trial=True)
    assert "free trial" in refusal(paying, addons={person: 1})[1]
    put_on(panel, paying, plans[0], day(-1))
    assert "has ended" in refusal(paying, addons={person: 1})[1]
    put_on(panel, paying, plans[0], None)
    assert "never ends" in refusal(paying, addons={person: 1})[1]


def test_an_addon_taken_off_sale_can_only_be_renewed(paying, panel, plans, addons, pay_page):  # noqa: F811
    person = addons["person"]
    buy(paying, pay_page, addons={person: 2})
    row = next(one for one in panel.ok("GET", "/api/plans")["addons"] if one["id"] == person)
    assert row["shops"] == 1
    panel.ok("PUT", f"/api/addons/{person}", json={**row, "on_sale": False})
    assert mine(paying, person)["paid"] == 2
    assert refusal(paying, addons={person: 1})[0] == 404
    assert refusal(paying, plan_id=plans[0], months=1, addons={person: 3})[0] == 404
    paying.ok("POST", "/api/subscription/quote", json={"plan_id": plans[0], "months": 1, "addons": {person: 2}})


def test_an_addon_without_a_price_is_not_shown(shop, panel):
    seeded = {one["name"]: one for one in panel.ok("GET", "/api/plans")["addons"]}
    assert {"GST reports", "E-way bills", "E-invoices", "Extra person", "Extra store"} <= set(seeded)
    assert seeded["Extra person"]["id"] not in [one["id"] for one in shop.ok("GET", "/api/subscription")["addons"]]


# ---- The team ----


def test_the_team_gives_an_addon_for_free(paying, panel, plans, addons, pay_page):  # noqa: F811
    path = f"/api/shops/{shop_id(paying)}/addons/{addons['accounts']}"
    end = paying.ok("GET", "/api/subscription")["ends_on"]
    panel.ok("PUT", path, json={"given": 1})
    assert paying.owner.get("/api/accounts").status_code == 200
    assert "only once" in refusal(paying, addons={addons["accounts"]: 1})[1]
    offer = buy(paying, pay_page, plan_id=plans[0], months=1)
    # It costs nothing, so the days that are left are worth the same as before.
    assert offer["ends_on"] == str(billing.add_months(date.fromisoformat(end), 1))
    assert paying.owner.get("/api/accounts").status_code == 200
    panel.ok("PUT", path, json={"given": 0})
    assert paying.owner.get("/api/accounts").status_code == 402
    assert panel.ok("GET", f"/api/shops/{shop_id(paying)}")["addons"] == []


def test_the_team_records_a_payment_for_addons(paying, panel, plans, addons):  # noqa: F811
    end = paying.ok("GET", "/api/subscription")["ends_on"]
    subscribe(panel, paying, plans[1], months=None, addons={addons["person"]: 2})
    now = panel.ok("GET", f"/api/shops/{shop_id(paying)}")
    assert (now["plan_id"], now["ends_on"], now["max_users"]) == (plans[0], end, 4)
    path = f"/api/shops/{shop_id(paying)}/payments"
    body = {"id": str(uuid4()), "plan_id": plans[0], "months": None, "amount": 5_000, "method": "cash"}
    assert panel.owner.post(path, json=body).status_code == 422
    put_on(panel, paying, plans[0], None)
    assert panel.owner.post(path, json={**body, "addons": {addons["person"]: 1}}).status_code == 409


def test_addons_in_the_panel(panel, addons):
    viewer = panel.member("money.plans.view")
    assert viewer.get("/api/plans").json()["addons"]
    body = {"name": uuid4().hex, "users": 1}
    assert viewer.post("/api/addons", json=body).status_code == 403
    assert panel.owner.post("/api/addons", json={"name": uuid4().hex}).status_code == 422
    assert panel.owner.post("/api/addons", json={**body, "tabs": ["billing.counter"]}).status_code == 422
    made = panel.ok("POST", "/api/addons", json=body)["id"]
    assert panel.owner.post("/api/addons", json=body).status_code == 409
    panel.ok("DELETE", f"/api/addons/{made}")


def test_an_addon_that_was_sold_cannot_be_deleted(paying, panel, plans, addons):  # noqa: F811
    subscribe(panel, paying, plans[0], months=None, addons={addons["person"]: 1})
    assert panel.owner.delete(f"/api/addons/{addons['person']}").status_code == 409
    subscribe(panel, paying, plans[0])  # The shop no longer has it, but its invoice names it.
    assert panel.owner.delete(f"/api/addons/{addons['person']}").status_code == 409


def test_other_shops_do_not_get_it(paying, other_shop, panel, plans, addons):  # noqa: F811
    put_on(panel, other_shop, plans[0], day(20))
    subscribe(panel, paying, plans[0], months=None, addons={addons["accounts"]: 1, addons["person"]: 5})
    assert paying.owner.get("/api/accounts").status_code == 200
    assert other_shop.owner.get("/api/accounts").status_code == 402
    assert other_shop.ok("GET", "/api/subscription")["max_users"] == 2


# ---- E-way bills and e-invoices are separate now ----


def test_eway_bills_without_einvoices(shop, panel):
    plan = panel.ok("POST", "/api/plans", json={"name": uuid4().hex, "left_out": ["billing.einvoices"]})["id"]
    put_on(panel, shop, plan, day(5))
    codes = f"/api/documents/{uuid4()}/codes"
    assert shop.owner.get(f"/api/eway/{uuid4()}").status_code == 404
    assert shop.owner.get("/api/einvoices?start=2026-12-01&end=2026-12-02").status_code == 402
    assert shop.owner.post(codes, json={"kind": "eway", "number": "1" * 12}).status_code == 404
    assert shop.owner.post(codes, json={"kind": "einvoice", "number": "a" * 64}).status_code == 403
