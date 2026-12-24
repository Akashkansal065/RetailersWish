"""Average cost, running stock totals, levels per store, locked months, and bringing in dues."""

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

import psycopg
import pytest

from app.core import day_start, today

DAY = str(today())
PERIOD = f"start={DAY}&end={DAY}"


def buy(shop, supplier, *lines, day=None, **more):
    """A line is (item, qty, price)."""
    body = {
        "id": str(uuid4()), "supplier_id": supplier, "supplier_ref": uuid4().hex[:12],
        "supplier_date": str(day or today()),
        "lines": [{"item_id": i["id"], "qty": q, "price": p, "gst_bp": 0} for i, q, p in lines],
        "total": sum(q * p // 1000 for _, q, p in lines), **more,
    }
    shop.ok("POST", "/api/purchases", json=body)
    return body["id"]


def books(shop, day=DAY):
    found = shop.ok("GET", f"/api/reports/books?start={day}&end={day}")
    stock = next(one["amount"] for one in found["balance_sheet"]["assets"] if one["name"] == "Stock")
    return stock, found["profit_and_loss"]["net_profit"]


def flags(shop, bill, who=None):
    return shop.ok("GET", f"/api/bills/{bill['id']}", who)["flags"]


# ---- Average cost ----


def test_one_dear_purchase_makes_no_profit(shop):
    oil, gupta = shop.item("Oil", 20000), shop.party("supplier", "Gupta")
    buy(shop, gupta, (oil, 100_000, 10000))
    buy(shop, gupta, (oil, 1000, 15000))
    assert books(shop) == (1_015_000, 0)
    shop.sell((oil, 1000))  # At 200, and it cost 100.50 on average.
    assert books(shop) == (1_015_000 - 10050, 20000 - 10050)


def test_sending_a_purchase_back_leaves_the_old_cost(shop):
    oil, gupta = shop.item("Oil", 20000, cost=9000, opening=10_000), shop.party("supplier", "Gupta")
    dear = buy(shop, gupta, (oil, 5000, 15000))
    assert books(shop)[1] == 0
    shop.ok("POST", "/api/purchase-returns", json={
        "id": str(uuid4()), "purchase_id": dear, "lines": [{"line": 1, "qty": 5000}]})
    assert books(shop) == (90_000, 0)


def test_goods_that_come_back_cost_what_they_did(shop):
    oil, gupta = shop.item("Oil", 20000), shop.party("supplier", "Gupta")
    buy(shop, gupta, (oil, 2000, 10000))
    bill = shop.sell((oil, 2000))
    buy(shop, gupta, (oil, 2000, 14000))
    shop.ok("POST", "/api/returns", json={
        "id": str(uuid4()), "bill_id": bill["id"], "lines": [{"line": 1, "qty": 2000}],
        "refunds": [{"method": "cash", "amount": 40000}]})
    assert books(shop) == (48_000, 0)


def test_goods_sold_before_they_were_entered(shop):
    oil, gupta = shop.item("Oil", 20000), shop.party("supplier", "Gupta")
    shop.sell((oil, 3000))
    buy(shop, gupta, (oil, 10_000, 10000))
    assert books(shop) == (70_000, 60000 - 30_000)


def test_goods_between_two_stores_still_count(shop):
    oil, gupta = shop.item("Oil", 20000), shop.party("supplier", "Gupta")
    first = shop.ok("GET", "/api/stores")[0]["id"]
    second = shop.ok("POST", "/api/stores", json={"name": "Second", "address": ""})["id"]
    here = {"X-Store": first}
    shop.ok("POST", "/api/purchases", headers=here, json={
        "id": str(uuid4()), "supplier_id": gupta, "supplier_ref": "1", "supplier_date": DAY,
        "lines": [{"item_id": oil["id"], "qty": 10_000, "price": 10000, "gst_bp": 0}], "total": 100_000})
    shop.ok("POST", "/api/transfers", headers=here, json={
        "id": str(uuid4()), "to_store": second, "lines": [{"item_id": oil["id"], "qty": 10_000}]})
    shop.ok("POST", "/api/purchases", headers=here, json={
        "id": str(uuid4()), "supplier_id": gupta, "supplier_ref": "2", "supplier_date": DAY,
        "lines": [{"item_id": oil["id"], "qty": 10_000, "price": 20000, "gst_bp": 0}], "total": 200_000})
    assert books(shop) == (300_000, 0)


def test_a_cost_typed_by_hand_replaces_the_average(shop):
    oil, gupta = shop.item("Oil", 20000), shop.party("supplier", "Gupta")
    buy(shop, gupta, (oil, 1000, 10000), (oil, 1000, 12000))
    shop.ok("PATCH", f"/api/items/{oil['id']}", json={"cost": 12000, "name": "Fine oil"})  # not changed
    assert books(shop)[0] == 22000
    shop.ok("PATCH", f"/api/items/{oil['id']}", json={"cost": 9000})
    assert books(shop)[0] == 18000


def test_the_history_shows_no_average(shop):
    oil, gupta = shop.item("Oil", 20000, cost=10000, opening=1000), shop.party("supplier", "Gupta")
    buy(shop, gupta, (oil, 1000, 12000))
    changes = [c for c in shop.ok("GET", "/api/changes") if c["table_name"] == "items" and c["action"] == "update"]
    assert [c["after"] for c in changes] == [{"cost": 12000}]


# ---- Selling below cost ----


def test_selling_below_cost_is_marked_for_those_who_may_know(shop):
    shop.regular_gst()
    oil = shop.item("Oil", 11800, 1800, cost=9000, opening=10_000)
    shop.add("ravi")
    ravi = shop.sign_in("ravi")
    good = shop.sell((oil, 1000, 1000), who=ravi)
    bad = shop.sell((oil, 1000, 1800), who=ravi)  # 100.00 with GST is 84.75 without.
    assert "Sold below cost" not in flags(shop, good)
    assert "Sold below cost" in flags(shop, bad)
    assert "Sold below cost" not in flags(shop, bad, ravi)
    seen = {one["id"]: one["flags"] for one in shop.ok("GET", "/api/bills", ravi)}
    assert "Sold below cost" not in seen[bad["id"]]
    listed = {one["id"]: one["flags"] for one in shop.ok("GET", "/api/bills?to_check=true")}
    assert "Sold below cost" in listed[bad["id"]]


def test_the_rounding_of_the_average_is_not_a_loss(shop):
    oil, gupta = shop.item("Oil", 10033), shop.party("supplier", "Gupta")
    buy(shop, gupta, (oil, 1000, 10033), (oil, 1000, 10034))
    assert flags(shop, shop.sell((oil, 1000))) == []


# ---- Running totals ----


def test_totals_are_the_sum_of_the_movements_even_at_once(shop, admin):
    items = [shop.item(f"Item {n}", 1000, opening=50_000) for n in range(6)]
    shop.sell((items[0], 1000))
    orders = [items, items[::-1], items[3:] + items[:3]]
    batches = [[shop.bill(*[(one, 1000) for one in orders[(n + k) % 3]]) for k in range(4)] for n in range(8)]
    singles = [[shop.bill(*[(one, 1000) for one in orders[n % 3]])] for n in range(8)]
    with ThreadPoolExecutor(8) as pool:
        assert all(set(one) == {"saved"} for one in pool.map(lambda bills: shop.send(*bills), batches + singles))
    assert shop.stock() == {one["name"]: 50_000 - 40_000 - (1000 if one is items[0] else 0) for one in items}
    assert admin.execute(
        "SELECT count(*) FROM (SELECT store_id, item_id, batch_id, sum(qty) FROM stock_moves GROUP BY 1, 2, 3 "
        "EXCEPT SELECT store_id, item_id, batch_id, qty FROM stock_totals) x").fetchone()[0] == 0


def test_the_web_server_cannot_write_a_total(shop):
    with psycopg.connect(os.environ["DATABASE_URL"]) as db, pytest.raises(psycopg.errors.InsufficientPrivilege):
        db.execute("UPDATE stock_totals SET qty = 0")


# ---- Levels per store ----


def test_each_store_has_its_own_level(shop):
    oil = shop.item("Oil", 1000, low_stock=2000, opening=5000)
    first = shop.ok("GET", "/api/stores")[0]
    second = shop.ok("POST", "/api/stores", json={"name": "Second", "address": ""})["id"]
    there, here = {"X-Store": second}, {"X-Store": first["id"]}

    def level(headers=None):
        row = shop.ok("GET", "/api/stock", headers=headers)[0]
        return row["low_stock"], row["own_level"], row["low_stores"]

    shop.ok("POST", "/api/stock/levels", headers=there, json={"item_id": oil["id"], "low_stock": 8000})
    assert level(there) == (8000, True, ["Second"])
    assert level(here) == (2000, False, [])
    assert level() == (2000, False, ["Second"])
    assert shop.ok("GET", "/api/reports/today")["low_stock"] == 1
    assert shop.ok("GET", "/api/reports/today", headers=here)["low_stock"] == 0
    assert shop.ok("GET", "/api/orders/suggestions", headers=there)[0]["suggested"] == 16_000
    assert shop.ok("GET", "/api/orders/suggestions", headers=here) == []
    shop.ok("POST", "/api/stock/levels", headers=there, json={"item_id": oil["id"], "low_stock": None})
    assert level(there) == (2000, False, [])


# ---- Locked months ----


def test_a_locked_month_stays_as_it_was(shop):
    shop.regular_gst()
    last = today() - timedelta(days=10)
    entry = {"id": str(uuid4()), "day": str(last), "note": "", "lines": [
        {"account": "bank", "amount": 5000}, {"account": "cash", "amount": -5000}]}
    shop.ok("POST", "/api/books-lock", json={"until": str(last)})
    assert shop.ok("GET", "/api/books-lock") == {"until": str(last)}
    assert shop.owner.post("/api/journals", json=entry).status_code == 409
    oil, gupta = shop.item("Oil", 11800, 1800), shop.party("supplier", "Gupta")
    shop.ok("POST", "/api/purchases", json={
        "id": str(uuid4()), "supplier_id": gupta, "supplier_ref": "1", "supplier_date": str(last),
        "lines": [{"item_id": oil["id"], "qty": 1000, "price": 10000, "gst_bp": 1800}], "total": 11800})
    gst = lambda day: shop.ok("GET", f"/api/reports/gst?start={day}&end={day}")["purchases"]
    assert gst(last) == [] and gst(DAY)[0]["cgst"] == 900
    late = shop.sell((oil, 1000), at=day_start(last))
    assert "Dated in a locked month" in flags(shop, late)
    shop.ok("POST", "/api/books-lock", json={"until": None})
    shop.ok("POST", "/api/journals", json=entry)
    assert shop.owner.post("/api/books-lock", json={"until": DAY}).status_code == 422


def test_only_some_people_may_lock(shop):
    shop.add("maya", "Manager")
    shop.add("asha", "Accountant")
    body = {"until": str(today() - timedelta(days=1))}
    assert shop.sign_in("maya").post("/api/books-lock", json=body).status_code == 403
    assert shop.sign_in("asha").post("/api/books-lock", json=body).status_code == 204


# ---- Bringing in customers and suppliers ----


def bring(shop, kind, text, save=True, who=None):
    return (who or shop.owner).post(f"/api/{kind}s/import?save={str(save).lower()}", content=text.encode())


def test_customers_and_their_dues_come_in(shop):
    meena = shop.party("customer", "Meena", phone="98765 43210", opening=500)
    text = ("Name,Mobile,GSTIN,City,Opening due,Credit limit\n"
            "Ravi,9000000001,,Pune,\"1,250.50\",5000\n"
            "Asha,,,Pune,-200,\n"
            "Meena Shah,+919876543210,,Nashik,900,\n")
    looked = bring(shop, "customer", text, save=False).json()
    assert (looked["new"], looked["changed"], looked["opening"], looked["skipped"], looked["saved"]) == (2, 1, 105050, 1, False)
    assert len(shop.ok("GET", "/api/customers")) == 1
    assert bring(shop, "customer", text).json()["saved"]
    found = {one["name"]: one for one in shop.ok("GET", "/api/customers")}
    assert {name: one["balance"] for name, one in found.items()} == {"Ravi": 125050, "Asha": -20000, "Meena Shah": 500}
    assert found["Meena Shah"]["id"] == meena and found["Ravi"]["credit_limit"] == 500000
    again = bring(shop, "customer", text).json()  # A second time doubles nothing.
    assert (again["new"], again["changed"]) == (0, 3)
    assert sum(one["balance"] for one in shop.ok("GET", "/api/customers")) == 125050 - 20000 + 500


def test_one_bad_row_saves_nothing(shop):
    reply = bring(shop, "supplier", "Name,GSTIN,Due\nGupta,27AAAAA0000A1Z5,100\nShah,123,5\nGupta 2,27AAAAA0000A1Z5,1\n").json()
    assert [one["row"] for one in reply["errors"]] == [3, 4] and not reply["saved"]
    assert shop.ok("GET", "/api/suppliers") == []
    assert bring(shop, "supplier", "Phone\n1\n").status_code == 422


def test_import_needs_the_right_to_set_credit(shop):
    role = shop.new_role("Desk", "customers.list.view", "customers.list.edit")
    shop.ok("POST", "/api/users", json={"username": "desk", "name": "Desk", "role_id": role, "password": "correct horse"})
    desk = shop.sign_in("desk")
    assert bring(shop, "customer", "Name,Credit limit\nRavi,5\n", who=desk).status_code == 403
    assert bring(shop, "customer", "Name\nRavi\n", who=desk).json()["saved"]
