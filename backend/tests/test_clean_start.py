"""Taking the practice bills away before a shop bills in earnest."""

import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from test_stores import add_stock

from app import clean_start, forget
from app.core import today

PERIOD = f"start={today()}&end={today()}"


def tonight(admin):
    return forget.run(os.environ["ADMIN_DATABASE_URL"])


def practised(shop):
    shop.code = shop.ok("GET", "/api/business")["code"]
    shop.soap = shop.item("Soap", 10000, 1800, cost=6000)
    shop.meena = shop.party("customer", "Meena", opening=5000)
    add_stock(shop, shop.soap, shop.ok("GET", "/api/me")["stores"][0]["id"], 5000)
    shop.bill1 = shop.sell((shop.soap, 1000), party=shop.meena, paid=[])
    shop.ok("POST", "/api/expenses", json={"id": str(uuid4()), "method": "cash", "amount": 900, "category": "Tea"})


def test_every_table_is_sorted(admin):
    tables = {row[0] for row in admin.execute(
        "SELECT c.relname FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid WHERE c.relkind = 'r' "
        "AND c.relnamespace = 'public'::regnamespace AND a.attname = 'business_id' AND NOT a.attisdropped")}
    assert clean_start.GOES | clean_start.STAYS == tables
    assert not clean_start.GOES & clean_start.STAYS


def test_practice_goes_and_the_lists_stay(shop, other_shop, admin):
    practised(shop)
    practised(other_shop)
    old = shop.bill((shop.soap, 1000))  # still on the counter
    assert shop.ok("GET", "/api/clean-start")["bills"] == 1
    assert shop.owner.post("/api/clean-start", json={"code": "other"}).status_code == 422
    shop.ok("POST", "/api/clean-start", json={"code": shop.code})
    assert shop.ok("GET", "/api/reports/today")["bills"] == 1  # Nothing goes before the backup.
    tonight(admin)
    assert shop.ok("GET", "/api/clean-start")["last"]["done_at"]
    assert shop.stock() == {"Soap": 0} and shop.balance("customer", shop.meena) == 0
    assert all(row["balance"] == 0 for row in shop.ok("GET", "/api/accounts")["accounts"])
    assert [row["name"] for row in shop.ok("GET", "/api/customers")] == ["Meena"]
    # The other shop did not ask.
    assert other_shop.stock() == {"Soap": 4000} and other_shop.balance("customer", other_shop.meena) == 15000
    # Practice bills that come late are not taken, and real ones start at 1.
    [reply] = shop.ok("POST", "/api/bills", json=[old])
    assert reply["status"] == "refused" and "practising" in reply["reason"]
    assert shop.ok("GET", f"/api/counter-data?code={shop.counter}")["last_seq"]["seq"] == 0
    shop.seq = 0
    real = shop.sell((shop.soap, 1000), at=datetime.now(UTC) + timedelta(seconds=1))
    assert real["number"].endswith("/000001")
    shop.party("supplier", "Gupta")


def test_it_can_be_called_off(shop, admin):
    practised(shop)
    shop.ok("POST", "/api/clean-start", json={"code": shop.code})
    shop.ok("POST", "/api/clean-start", json={"code": shop.code})  # A second click is no second request.
    shop.ok("DELETE", "/api/clean-start")
    tonight(admin)
    assert shop.stock() == {"Soap": 4000}


def test_real_books_are_safe(shop, admin):
    practised(shop)
    shop.add("ravi", "Manager")
    shop.ok("PATCH", f"/api/roles/{shop.role('Manager')}", json={"permissions": ["business.details.edit"]})
    assert shop.sign_in("ravi").post("/api/clean-start", json={"code": shop.code}).status_code == 403
    shop.ok("POST", "/api/clean-start", json={"code": shop.code})
    # The shop came into real use before the night.
    shop.ok("POST", f"/api/documents/{shop.bill1['id']}/codes", json={"kind": "eway", "number": "1" * 12})
    tonight(admin)
    seen = shop.ok("GET", "/api/clean-start")
    assert "e-way bill" in seen["last"]["problem"] and seen["bills"] == 1
    assert shop.owner.post("/api/clean-start", json={"code": shop.code}).status_code == 409


def test_an_old_shop_cannot_do_it(shop, admin):
    practised(shop)
    admin.execute("UPDATE businesses SET created_at = now() - interval '91 days' WHERE code = %s", (shop.code,))
    assert "90 days" in shop.owner.post("/api/clean-start", json={"code": shop.code}).json()["detail"]
