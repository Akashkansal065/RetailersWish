"""Contracts, turnover discounts, late interest, points that expire, levels by spending, commission and orders."""

import os
from datetime import timedelta
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row
from test_accounts import balance

from app import jobs, loyalty, members
from app.core import today


def older(admin, table, days, where):
    """Move something into the past, which the shop itself cannot do."""
    admin.execute("SELECT set_config('app.forgetting', 'on', false)")
    admin.execute(f"UPDATE {table} SET at = at - interval '{days} days' WHERE {where}")


def run_job(shop, job):
    business, user = UUID(shop.ok("GET", "/api/business")["id"]), UUID(shop.ok("GET", "/api/users")[0]["id"])
    with psycopg.connect(os.environ["ADMIN_DATABASE_URL"], row_factory=dict_row) as db, db.transaction():
        return job(jobs.caller_for(db, business, user))


def test_the_other_item_is_free_when_it_is_on_the_bill(shop):
    paste, brush = shop.item("Paste", price=10000), shop.item("Brush", price=3000)
    offer = {"id": str(uuid4()), "name": "Brush free", "kind": "other_free", "scope": "items", "value": 10000, "buy": 2, "get": 1,
             "items": [{"item_id": paste["id"]}], "starts": f"{today()}"}
    assert shop.owner.post("/api/offers", json=offer).status_code == 422
    shop.ok("POST", "/api/offers", json={**offer, "gift_id": brush["id"]})
    good = shop.bill((paste, 2000), (brush, 1000, 3000), offers=[{"id": offer["id"], "amount": 3000}])
    many = shop.bill((paste, 2000), (brush, 2000, 6000), offers=[{"id": offer["id"], "amount": 6000}])
    assert shop.send(good, many) == ["saved", "saved"]
    flags = {b["number"]: b["flags"] for b in shop.ok("GET", "/api/bills")}
    assert flags[good["number"]] == []
    assert flags[many["number"]] == ["Offers differ from the current ones"]


def test_commission_stays_as_it_was_on_the_day(shop):
    seller = str(uuid4())
    shop.ok("POST", "/api/salespeople", json={"id": seller, "name": "Ravi", "commission_bp": 500})
    shirt, bag = shop.item("Shirt"), shop.item("Bag", no_commission=True)
    shop.sell((shirt, 2000), (bag, 1000), salesperson_id=seller)
    shop.ok("PATCH", f"/api/salespeople/{seller}", json={"commission_bp": 1000})
    [found] = shop.ok("GET", f"/api/reports/salespeople?start={today()}&end={today()}")
    assert (found["taxable"], found["commission"]) == (30000, 1000)


def test_an_item_with_a_discount_limit_of_its_own(shop):
    shop.ok("PATCH", "/api/business", json={"discount_limit": 10})
    shop.add("ravi")
    ravi = shop.sign_in("ravi")
    milk, soap = shop.item("Milk", discount_limit=0), shop.item("Soap", discount_limit=30)
    bills = [shop.bill((milk, 1000, 500), who=ravi), shop.bill((soap, 1000, 3000), who=ravi)]
    assert shop.send(*bills, who=ravi) == ["saved", "saved"]
    flags = {b["number"]: b["flags"] for b in shop.ok("GET", "/api/bills")}
    assert (flags[bills[0]["number"]], flags[bills[1]["number"]]) == (["Discount above the limit"], [])


def test_points_expire_oldest_first(shop, admin):
    shop.ok("PATCH", "/api/business", json={"point_spend": 10000, "point_value": 100, "point_days": 90})
    meena = shop.party("customer", "Meena")

    def points(n):
        shop.ok("POST", f"/api/customers/{meena}/points", json={"id": str(uuid4()), "points": n, "note": "x"})
    points(100)
    older(admin, "point_entries", 100, f"party_id = '{meena}'")
    points(30)
    points(-40)
    assert run_job(shop, loyalty.expire_points) == 1
    assert shop.ok("GET", f"/api/customers/{meena}")["points"] == 30
    assert run_job(shop, loyalty.expire_points) == 0


def test_a_level_comes_by_spending_and_never_replaces_a_paid_one(shop):
    silver, gold, paid = (str(uuid4()) for _ in range(3))
    for level, name, spend in ((silver, "Silver", 100000), (gold, "Gold", 300000), (paid, "Paid", None)):
        shop.ok("POST", "/api/member-levels", json={"id": level, "name": name, "months": 12, "spend": spend})
    tv = shop.item("TV", price=100000)
    meena, asha = shop.party("customer", "Meena"), shop.party("customer", "Asha")
    shop.ok("PATCH", f"/api/customers/{asha}", json={"level_id": paid})
    for one in (meena, asha):
        shop.sell((tv, 2000), party=one)

    def level(party):
        return shop.ok("GET", f"/api/customers/{party}")["level_id"]
    assert run_job(shop, members.raise_levels) == 1
    assert (level(meena), level(asha)) == (silver, paid)
    shop.sell((tv, 1000), party=meena)
    run_job(shop, members.raise_levels)
    assert level(meena) == gold
    assert run_job(shop, members.raise_levels) == 0


def test_a_contract_is_billed_every_few_months_and_has_visits(shop):
    service = shop.item("Service", price=50000, is_service=True)
    meena, contract = shop.party("customer", "Meena"), str(uuid4())
    body = {"id": contract, "party_id": meena, "item_id": service["id"], "price": 40000, "every": 3,
            "next_on": f"{today()}", "ends": f"{today() + timedelta(days=364)}", "visits": 4}
    for _ in range(2):
        shop.ok("POST", "/api/contracts", json=body)
    [found] = shop.ok("GET", "/api/contracts")
    assert (found["due"], len(found["visits"])) == (True, 4)
    bill = shop.bill(({**service, "price": 40000}, 1000), party=meena, from_id=contract)
    assert shop.send(bill) == ["saved"]
    assert shop.ok("GET", "/api/bills")[0]["flags"] == []  # The agreed price is known.
    for _ in range(2):
        shop.ok("POST", f"/api/contracts/{contract}/billed", json={"on": f"{today()}"})
    [found] = shop.ok("GET", "/api/contracts")
    assert found["due"] is False and found["next_on"] == f"{members.months_after(today(), 3)}"
    shop.ok("PATCH", f"/api/contract-visits/{found['visits'][0]['id']}", json={"done_on": f"{today()}"})
    assert shop.ok("GET", "/api/contracts")[0]["visits"][0]["done_on"] == f"{today()}"


def test_a_discount_for_what_a_customer_bought_in_a_period(shop, admin):
    rice, soap = shop.item("Rice", price=100000, brand="Good"), shop.item("Soap", price=100000)
    meena = shop.party("customer", "Meena")
    shop.sell((rice, 3000), (soap, 1000), party=meena, paid=[])
    older(admin, "documents", 5, f"party_id = '{meena}'")
    rebate = {"id": str(uuid4()), "name": "Good rice", "starts": f"{today() - timedelta(days=30)}", "ends": f"{today() - timedelta(days=1)}",
              "scope": "brand", "scope_name": "good", "slabs": [[300000, 200], [100000, 100]]}
    shop.ok("POST", "/api/rebates", json=rebate)
    path = f"/api/rebates/{rebate['id']}"
    [row] = shop.ok("GET", path)["customers"]
    assert (row["bought"], row["discount"], row["given"], row["next"]) == (300000, 6000, None, None)
    given = {"id": str(uuid4()), "party_id": meena}
    for _ in range(2):
        shop.ok("POST", path + "/give", json=given)
    assert shop.owner.post(path + "/give", json={**given, "id": str(uuid4())}).status_code == 409
    assert shop.balance("customer", meena) == 400000 - 6000
    assert balance(shop, "clearing") == 0
    shop.ok("POST", f"/api/customers/{meena}/payments/{given['id']}/cancel")
    assert shop.ok("GET", path)["customers"][0]["given"] is None


def test_open_bills_and_interest_for_paying_late(shop, admin):
    shop.regular_gst()
    shop.ok("PATCH", "/api/business", json={"late_bp": 3650, "late_free": 5})
    tv = shop.item("TV", price=1180000, gst=1800)
    meena = shop.party("customer", "Meena", credit_days=10)
    first, second = (shop.sell((tv, 1000), party=meena, paid=[]) for _ in range(2))
    admin.execute("SELECT set_config('app.forgetting', 'on', false)")
    for bill, days in ((first, 60), (second, 25)):
        admin.execute(f"UPDATE documents SET at = at - interval '{days} days', due = due - {days} WHERE id = '{bill['id']}'")
        admin.execute(f"UPDATE party_entries SET at = at - interval '{days} days' WHERE document_id = '{bill['id']}'")
    shop.ok("POST", f"/api/customers/{meena}/payments", json={"id": str(uuid4()), "method": "cash", "amount": 1000000})
    found = shop.ok("GET", f"/api/customers/{meena}")["open"]
    assert [(one["number"], one["left"]) for one in found] == [(first["number"], 180000), (second["number"], 1180000)]
    rows = {one["number"]: one for one in shop.ok("GET", "/api/late-interest")}
    # A tenth of a percent a day: 45 days on what is left of the first bill, 10 days on the second.
    assert (rows[first["number"]]["days"], rows[first["number"]]["interest"]) == (45, 8100)
    assert (rows[second["number"]]["days"], rows[second["number"]]["interest"]) == (10, 11800)
    ask = {"id": str(uuid4()), "document_id": second["id"], "amount": 11800}
    assert shop.owner.post("/api/late-interest", json={**ask, "amount": 99900}).status_code == 422
    for _ in range(2):
        shop.ok("POST", "/api/late-interest", json=ask)
    assert shop.balance("customer", meena) == 1360000 + 11800
    assert [one["number"] for one in shop.ok("GET", "/api/late-interest")] == [first["number"]]
    note = shop.ok("GET", f"/api/returns/{shop.ok('GET', '/api/bills/' + second['id'])['changes'][0]['id']}")
    assert (note["taxable"], note["cgst"] + note["sgst"]) == (10000, 1800)  # GST of the goods


def test_no_interest_unless_the_shop_sets_a_rate(shop):
    assert shop.ok("GET", "/api/late-interest") == []


def test_last_bills_and_the_customers_own_order_number(shop):
    soap, meena = shop.item("Soap"), shop.party("customer", "Meena")
    bills = [shop.bill((soap, 1000), party=meena, party_ref="PO-7") for _ in range(2)]
    assert shop.send(*bills) == ["saved", "saved"]
    flags = {b["number"]: b["flags"] for b in shop.ok("GET", "/api/bills")}
    assert flags[bills[0]["number"]] == [] and flags[bills[1]["number"]] == ["The customer's order number is on an earlier bill"]
    last = shop.ok("GET", f"/api/customers/{meena}/last-bills")
    assert len(last) == 2 and last[0]["lines"][0]["price"] == 10000
    assert shop.ok("GET", f"/api/bills/{bills[0]['id']}")["party_ref"] == "PO-7"


def test_an_order_warns_when_all_open_orders_pass_the_credit_limit(shop):
    soap, meena = shop.item("Soap"), shop.party("customer", "Meena", credit_limit=25000)

    def order(kind="order"):
        return shop.ok("POST", "/api/sale-orders", json={
            "id": str(uuid4()), "kind": kind, "party_id": meena, "lines": [{"item_id": soap["id"], "qty": 2000, "price": 10000, "discount": 0}]})
    assert "over_credit" not in order()
    assert "over_credit" not in order("quote")
    assert order()["over_credit"] == 15000


def test_a_repair_can_be_with_the_maker(shop):
    work = {"id": str(uuid4()), "kind": "repair", "party_name": "Meena", "thing": "Phone"}
    shop.ok("POST", "/api/workshop", json=work)
    shop.ok("POST", f"/api/workshop/{work['id']}/steps", json={"state": "sent"})
    assert shop.ok("GET", "/api/workshop")[0]["state"] == "sent"
