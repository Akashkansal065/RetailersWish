"""The Digital Personal Data Protection Act: notices, consent, requests, breaches, who looked,
and forgetting."""

import os
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from test_permissions import ROUTES, staff_with

from app import forget
from app.access import PERSONAL
from app.core import today
from app.privacy import NOTICE, TERMS

PHONE = "98110 22222"


def age(admin, table, where, by):
    """Move rows into the past, which only the database's owner can do."""
    with admin.transaction():
        admin.execute("SELECT set_config('app.forgetting', 'on', true)")
        assert admin.execute(f"UPDATE {table} SET {by} WHERE {where}").rowcount


def older(admin, table, years, where, column="at"):
    age(admin, table, where, f"{column} = {column} - interval '{years} years'")


def run():
    return forget.run(os.environ["ADMIN_DATABASE_URL"])


def ask(shop, kind="see", phone=PHONE, **more):
    body = {"id": str(uuid4()), "kind": kind, "name": "Meena", "phone": phone, **more}
    return body, TestClient(shop.app).post(f"/api/privacy/{shop.code}/requests", json=body)


def now(**ago):
    return (datetime.now(UTC) - timedelta(**ago)).isoformat()


# ---- The notice and the terms ----


def test_everyone_can_read_the_notice(shop):
    visitor = TestClient(shop.app)
    shop.ok("PATCH", "/api/business", json={"phone": "020 1111111"})
    found = visitor.get(f"/api/privacy/{shop.code.upper()}").json()
    assert (found["name"], found["privacy_phone"], found["keep_bills"], found["medical"]) == (
        "Test Shop", "020 1111111", 8, False)
    shop.ok("PATCH", "/api/privacy-settings", json={
        "privacy_name": "Anita", "privacy_phone": PHONE, "keep_bills": 10, "keep_customers": None})
    found = visitor.get(f"/api/privacy/{shop.code}").json()
    assert (found["privacy_name"], found["privacy_phone"], found["keep_customers"]) == ("Anita", PHONE, None)
    assert "gstin" not in found and "upi_id" not in found
    assert visitor.get("/api/privacy/no-such-shop").status_code == 404
    assert visitor.get("/api/privacy").json()["notice"] == NOTICE
    # The law asks for more than this for bills and for the Schedule H1 register.
    for short in ({"keep_bills": 7}, {"keep_rx": 2}, {"keep_customers": 0}):
        assert shop.owner.patch("/api/privacy-settings", json=short).status_code == 422


def test_sign_up_needs_a_yes_and_keeps_proof(server, admin):
    body = {"shop": "New", "code": f"new-{uuid4().hex[:10]}", "name": "Neha", "phone": PHONE,
            "username": "neha", "password": "correct horse"}
    visitor = TestClient(server)
    try:
        assert visitor.post("/api/sign-up", json=body).status_code == 422
        assert visitor.post("/api/sign-up", json={**body, "agreed": False}).status_code == 422
        assert visitor.post("/api/sign-up", json={**body, "agreed": True}).status_code == 201
    finally:
        admin.execute("DELETE FROM sign_ups")
    assert admin.execute(
        "SELECT a.person, a.version FROM agreements a JOIN businesses b ON b.id = a.business_id WHERE b.code = %s",
        (body["code"],)).fetchall() == [("Neha", TERMS)]
    assert visitor.post("/api/login", json={
        "shop_code": body["code"], "username": "neha", "password": "correct horse"}).status_code == 204
    assert visitor.get("/api/me").json()["privacy"]["terms"] is False


def test_an_older_shop_accepts_the_terms_later(shop):
    shop.add("ravi")
    ravi = shop.sign_in("ravi")
    assert shop.ok("GET", "/api/me")["privacy"] == {"terms": True, "breaches": 0}
    assert ravi.get("/api/me").json()["privacy"]["terms"] is False
    assert ravi.post("/api/privacy-terms").status_code == 403
    shop.ok("POST", "/api/privacy-terms")
    shop.ok("POST", "/api/privacy-terms")
    assert shop.ok("GET", "/api/me")["privacy"]["terms"] is False
    assert shop.ok("GET", "/api/privacy-overview")["accepted"]["person"] == "Anita"


# ---- Requests ----


def test_a_request_from_the_page(shop, other_shop):
    body, reply = ask(shop, "erase", text="Please forget me")
    assert reply.status_code == 201
    number = reply.json()["number"]
    assert ask(shop, "erase", id=body["id"])[1].json()["number"] == number  # Sent twice.
    found = shop.ok("GET", "/api/privacy-requests")
    assert [(r["number"], r["state"], r["by"]) for r in found] == [(number, "open", None)]
    assert datetime.fromisoformat(found[0]["answer_by"]) - datetime.fromisoformat(found[0]["at"]) == timedelta(days=90)
    assert other_shop.ok("GET", "/api/privacy-requests") == []
    path = f"/api/privacy-requests/{body['id']}"
    assert other_shop.owner.get(path).status_code == 404
    shop.ok("POST", path, json={"kind": "note", "text": "Called back, it is Meena"})
    assert shop.owner.post(path, json={"kind": "reopened", "text": "?"}).status_code == 409
    shop.ok("POST", path, json={"kind": "done", "text": "Erased"})
    assert shop.owner.post(path, json={"kind": "done", "text": "Erased"}).status_code == 409
    assert shop.ok("GET", "/api/privacy-requests") == []
    assert shop.ok("GET", "/api/privacy-requests?state=all")[0]["state"] == "done"
    shop.ok("POST", path, json={"kind": "reopened", "text": "Not all"})
    assert [e["kind"] for e in shop.ok("GET", path)["events"]] == ["note", "done", "reopened"]
    assert shop.ok("GET", "/api/privacy-overview")["open_requests"]["n"] == 1


def test_a_prankster_is_stopped(shop):
    assert [ask(shop, phone=p)[1].status_code for p in (PHONE, "+91 9811022222", "9811022222", "098110-22222")] == [
        201, 201, 201, 429]
    assert ask(shop, phone="98110 33333")[1].status_code == 201
    assert ask(shop, phone="12")[1].status_code == 422


def test_everything_about_one_person(shop, other_shop):
    shop.ok("PATCH", "/api/business", json={"medical": True})
    meena = shop.party("customer", "Meena", phone="+91-98110 22222", address="MG Road")
    other_shop.party("customer", "Not this Meena", phone=PHONE)
    soap = shop.item("Soap", 5000)
    shop.sell((soap, 1000), party=meena, rx={
        "patient": "Meena", "patient_address": "Pune", "doctor": "Dr Mehta", "doctor_reg": "1", "phone": PHONE})
    shop.ok("POST", "/api/employees", json={"id": str(uuid4()), "name": "Meena S", "phone": "9811022222",
            "joined": "2026-01-01", "store_id": shop.ok("GET", "/api/stores")[0]["id"], "pay_type": "monthly", "amount": 1})
    found = shop.ok("POST", "/api/privacy-person", json={"phone": PHONE})
    titles = [s["title"] for s in found["sections"]]
    assert titles == ["Customer and supplier record", "Bills, returns and purchases", "Prescriptions", "Employee record"]
    assert "MG Road" in str(found) and "Not this" not in str(found) and found["hidden"] == []
    assert [(r["id"], r["balance"]) for r in found["records"]] == [(meena, 0)]
    helper = staff_with(shop, "privacy.requests.edit")
    seen = helper.post("/api/privacy-person", json={"name": "meena"}).json()
    assert seen["hidden"] == ["Instalments", "Crates and deposits", "Repairs and alterations", "Daily deliveries", "Cheques", "Charges that come back", "Prescriptions", "Employee record", "Salaries",
                              "Extras and deductions", "Requests for leave", "Papers and things of the shop",
                              "Times of coming and going", "Salespeople"]
    assert "Dr Mehta" not in str(seen)
    assert shop.owner.post("/api/privacy-person", json={"phone": "123"}).status_code == 422
    assert shop.ok("POST", "/api/privacy-person", json={"phone": "90000 00000"})["sections"] == []


# ---- Consent ----


def test_consent_for_offers(shop, other_shop):
    meena = shop.party("customer", "Meena", phone=PHONE)
    path = f"/api/customers/{meena}/consent"
    assert shop.ok("GET", "/api/customers")[0]["offers"] is None
    assert shop.owner.post(path, json={"given": True, "how": "in_person"}).status_code == 422
    shop.ok("POST", path, json={"given": True, "how": "in_person", "adult": True})
    assert shop.ok("GET", "/api/customers")[0]["offers"] is True
    shop.ok("POST", path, json={"given": False, "how": "phone"})
    assert [(c["given"], c["how"], c["notice"]) for c in shop.ok("GET", path)] == [
        (False, "phone", NOTICE), (True, "in_person", NOTICE)]
    assert shop.ok("GET", "/api/customers")[0]["offers"] is False
    assert other_shop.owner.get(path).status_code == 404


# ---- Erasing ----


def test_a_customer_is_erased_a_year_after_the_last_bill(shop, admin):
    meena = shop.party("customer", "Meena", phone=PHONE, address="MG Road")
    soap = shop.item("Soap", 5000)
    due = shop.sell((soap, 1000), party=meena, party_name="Meena", paid=[("cash", 3000)])
    path = f"/api/privacy-erase/{meena}"
    assert shop.owner.post(path).status_code == 409  # They still owe money.
    shop.ok("POST", f"/api/customers/{meena}/payments", json={"id": str(uuid4()), "amount": 2000, "method": "cash"})
    day = date.fromisoformat(shop.ok("POST", path)["erase_on"])
    assert day == today() + timedelta(days=366)
    row = shop.ok("GET", "/api/customers")[0]
    assert (row["active"], row["erase_on"], row["offers"]) == (False, str(day), False)
    assert shop.owner.patch(f"/api/customers/{meena}", json={"active": True}).status_code == 409
    shop.ok("DELETE", path)
    assert shop.ok("GET", "/api/customers")[0]["active"]
    shop.ok("POST", path)
    run()
    assert shop.ok("GET", "/api/customers")[0]["name"] == "Meena"
    admin.execute("UPDATE parties SET erase_on = current_date WHERE id = %s", (meena,))
    run()
    row = shop.ok("GET", "/api/customers")[0]
    assert (row["name"], row["phone"], row["address"]) == ("Erased", "", "")
    history = [c for c in shop.ok("GET", "/api/changes?limit=200") if c["row_id"] == meena]
    assert history and "Meena" not in str(history) and "MG Road" not in str(history)
    assert shop.ok("GET", f"/api/bills/{due['id']}")["party_name"] == "Meena"  # GST law wants the bill.
    assert shop.owner.post(path).status_code == 404
    assert shop.owner.patch(f"/api/customers/{meena}", json={"name": "Meena"}).status_code == 404


def test_what_time_erases(shop, admin):
    shop.ok("PATCH", "/api/business", json={"medical": True})
    soap = shop.item("Soap", 5000)
    away, back, owes = (shop.party("customer", n, phone=PHONE) for n in ("Away", "Back", "Owes"))
    rx = {"patient": "Asha", "patient_address": "Pune", "doctor": "Dr Mehta", "doctor_reg": "1", "phone": PHONE}
    old = shop.sell((soap, 1000), party=away, party_name="Away", rx=rx)
    shop.sell((soap, 1000), party=back)
    shop.sell((soap, 1000), party=owes, paid=[])
    body, _ = ask(shop)
    three = f"'{away}', '{owes}', '{back}'"
    older(admin, "parties", 4, f"id IN ({three})", "created_at")
    older(admin, "documents", 4, f"party_id IN ('{away}', '{owes}')")
    older(admin, "party_entries", 4, f"party_id IN ('{away}', '{owes}')")
    older(admin, "privacy_requests", 4, f"id = '{body['id']}'")
    older(admin, "sign_ins", 1, f"business_id = (SELECT business_id FROM parties WHERE id = '{away}')")
    run()
    assert sorted(c["name"] for c in shop.ok("GET", "/api/customers")) == ["Back", "Erased", "Owes"]
    assert shop.ok("GET", f"/api/bills/{old['id']}")["rx"]["patient"] == "Erased"
    assert shop.ok("GET", "/api/privacy-requests?state=all")[0]["phone"] == ""
    assert shop.ok("GET", "/api/sign-ins") == []
    assert shop.ok("GET", f"/api/bills/{old['id']}")["party_name"] == "Away"
    older(admin, "documents", 5, f"id = '{old['id']}'")
    run()
    assert shop.ok("GET", f"/api/bills/{old['id']}")["party_name"] == "Erased"
    assert run() == {}  # Nothing is done twice.


def test_the_web_servers_cannot_switch_forgetting_on(shop):
    import psycopg

    for name in ("DATABASE_URL", "PANEL_DATABASE_URL"):
        with psycopg.connect(os.environ[name]) as db:
            db.execute("SELECT set_config('app.forgetting', 'on', true)")
            assert db.execute("SELECT forgetting()").fetchone() == (False,)


def test_a_closed_shop_is_erased_after_a_year(shop, other_shop, panel, admin):
    business = shop.ok("GET", "/api/business")["id"]
    shop.ok("PATCH", "/api/business", json={"medical": True, "phone": PHONE})
    soap = shop.item("Soap", 5000, barcode="8901234567890")
    for one in (shop, other_shop):
        meena = one.party("customer", "Meena", phone=PHONE)
        one.party("supplier", "Wholesaler")
        one.sell((soap if one is shop else one.item("Soap", 5000), 1000), party=meena)
    shop.ok("POST", "/api/help", json={"id": str(uuid4()), "subject": "Hello", "text": "Hi", "privacy": True})
    shop.ok("POST", "/api/privacy-terms")
    ask(shop)
    path = f"/api/shops/{business}"
    asked = panel.ok("GET", f"/api/questions?shop={business}")[0]
    assert asked["privacy"] and asked["answer_by"]
    code = {"code": shop.code}
    assert panel.owner.post(f"{path}/erase", json=code).status_code == 409
    panel.ok("POST", f"{path}/close", json={"reason": "Moved away"})
    assert panel.owner.post(f"{path}/erase", json={"code": "other"}).status_code == 422
    assert panel.ok("POST", f"{path}/erase", json=code)["erase_on"] == str(today() + timedelta(days=366))
    panel.ok("POST", f"{path}/reopen")
    assert panel.ok("GET", path)["erase_on"] is None
    panel.ok("POST", f"{path}/close", json={"reason": "Moved away"})
    panel.ok("POST", f"{path}/erase", json=code)
    run()
    assert panel.ok("GET", path)["name"] == "Test Shop"
    admin.execute("UPDATE subscriptions SET erase_on = current_date WHERE business_id = %s", (business,))
    assert run()["closed shops"] == 1
    left = {table: admin.execute(f"SELECT count(*) FROM {table} WHERE business_id = %s", (business,)).fetchone()[0]
            for (table,) in admin.execute("SELECT relname FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid "
                                          "WHERE relkind = 'r' AND attname = 'business_id'")}
    assert {table for table, rows in left.items() if rows} == {"subscriptions", "agreements"}
    assert panel.ok("GET", path)["name"] == "Erased shop"
    assert other_shop.ok("GET", "/api/customers")[0]["name"] == "Meena"


# ---- Breaches ----


def breach(**more):
    return {"title": "Lost phone", "found_at": now(hours=2), "what": "The customer list", **more}


def test_a_shop_writes_down_a_breach(shop, other_shop, panel):
    made = shop.ok("POST", "/api/breaches", json=breach())
    row = shop.ok("GET", "/api/breaches")[0]
    assert datetime.fromisoformat(row["report_by"]) - datetime.fromisoformat(row["found_at"]) == timedelta(hours=72)
    assert shop.ok("GET", "/api/me")["privacy"]["breaches"] == 1
    path = f"/api/breaches/{made['id']}"
    assert shop.owner.put(path, json=breach(closed_at=now())).status_code == 422
    assert other_shop.owner.put(path, json=breach()).status_code == 404
    shop.ok("PUT", path, json=breach(board_told_at=now(), board_report_at=now(), people_told_at=now(), closed_at=now()))
    assert shop.ok("GET", "/api/me")["privacy"]["breaches"] == 0
    assert made["id"] not in {b["id"] for b in panel.ok("GET", "/api/breaches")}
    assert any(c["table_name"] == "breaches" for c in shop.ok("GET", "/api/changes"))


def test_the_service_tells_the_shops(shop, other_shop, panel):
    made = panel.ok("POST", "/api/breaches", json=breach(title="Our server"))["id"]
    business = shop.ok("GET", "/api/business")["id"]
    assert panel.ok("POST", f"/api/breaches/{made}/tell", json={"shops": [business]}) == {"told": 1}
    assert other_shop.ok("GET", "/api/breaches") == []
    copy = shop.ok("GET", "/api/breaches")[0]
    assert (copy["title"], copy["from_service"]) == ("Our server", True)
    shop.ok("PUT", f"/api/breaches/{copy['id']}", json=breach(title="Our server", extent="All 40 customers"))
    panel.ok("PUT", f"/api/breaches/{made}", json=breach(title="Our server", measures="Closed the hole"))
    panel.ok("POST", f"/api/breaches/{made}/tell", json={"shops": [business]})
    copy = shop.ok("GET", "/api/breaches")
    assert [(c["extent"], c["measures"]) for c in copy] == [("All 40 customers", "Closed the hole")]
    listed = next(b for b in panel.ok("GET", "/api/breaches") if b["id"] == made)
    assert listed["shops"] == [{"id": business, "name": "Test Shop", "done": False}]
    assert panel.owner.post(f"/api/breaches/{copy[0]['id']}/tell", json={"shops": None}).status_code == 404
    assert panel.member("privacy.breaches.view").post("/api/breaches", json=breach()).status_code == 403


# ---- Who looked ----


# These show no person's details, or only the reader's own.
NOT_PERSONAL = {
    "/api/health", "/api/me", "/api/me/pay", "/api/me/data", "/api/privacy", "/api/privacy/{code}",
    "/api/privacy-overview", "/api/access-log", "/api/shop/{code}", "/api/sign-up",
    "/api/me/login", "/api/me/alerts", "/api/me/two-steps", "/api/proof", "/api/google", "/api/google/back",
    # Goods, money and settings. A supplier or a colleague may be named, but not described.
    "/api/accounts", "/api/batches", "/api/beats", "/api/breaches", "/api/business", "/api/clean-start", "/api/first-steps", "/api/gst-portal", "/api/gstin-lookup", "/api/closing",
    "/api/counts", "/api/counts/{count_id}", "/api/expenses", "/api/repeating-expenses", "/api/repeating-journals", "/api/help", "/api/help/{ticket}", "/api/items",
    "/api/journals", "/api/offers", "/api/orders", "/api/orders/suggestions", "/api/orders/{order_id}",
    "/api/permissions", "/api/price-lists", "/api/purchase-returns/{return_id}", "/api/purchases",
    "/api/purchases/{purchase_id}", "/api/reports/books", "/api/reports/gst", "/api/reports/profit",
    "/api/reports/sales", "/api/reports/today", "/api/roles", "/api/stock", "/api/stock/moves", "/api/stores",
    "/api/subscription", "/api/transfers", "/api/transfers/{transfer_id}", "/api/trips",
    "/api/books-lock", "/api/gst-match", "/api/reports/trend", "/api/reports/slow-stock",
    "/api/reports/supplier-prices", "/api/reports/gstr3b", "/api/reports/cmp08", "/api/reports/gstr9", "/api/statement-link/{token}/goods", "/api/suppliers/{party_id}/bills",
    "/api/suppliers/{party_id}/bills/{bill_id}", "/api/suppliers/{party_id}/notes", "/api/suppliers/{party_id}/notes/{note_id}", "/api/purchase-returns/{return_id}/sent", "/api/orders/{order_id}/sent", "/api/repacks", "/api/member-levels", "/api/claims", "/api/assistant", "/api/connections", "/api/bill-link/{token}",
    "/api/items/{item_id}/photo", "/api/products/{barcode}", "/api/shop/{code}/photos/{item_id}", "/api/shop/{code}/orders/{order_id}",
    "/api/payment-requests/{request_id}", "/api/statement-link/{token}", "/api/recipes", "/api/productions",
    "/api/receipts", "/api/receipts/{receipt_id}", "/api/stock-requests", "/api/stock-requests/{request_id}",
    "/api/assets", "/api/reports/stores", "/api/reports/stock-days", "/api/reports/losses", "/api/reports/cash-flow",
    "/api/reports/months", "/api/holidays", "/api/rebates", "/api/expense-limits", "/api/tds-kinds", "/api/price-asks",
}


def test_every_route_that_shows_people_is_written_down():
    """A new GET route goes into app/access.py, or here when it shows nobody's details."""
    routes = {r.path for r in ROUTES if "GET" in r.methods}
    assert set(PERSONAL) <= routes
    assert routes - set(PERSONAL) - NOT_PERSONAL == set(), "Personal data or not?"


def test_who_opened_what(shop, other_shop, admin):
    meena = shop.party("customer", "Meena")
    shop.add("ravi", "Manager")
    ravi = shop.sign_in("ravi")
    for _ in range(3):
        ravi.get(f"/api/customers/{meena}")
    ravi.get(f"/api/customers/{uuid4()}")  # Not found, so nothing was seen.
    seen = [(a["by"], a["what"], a["about"]) for a in shop.ok("GET", "/api/access-log")]
    assert seen.count(("Ravi", "A customer's account", "Meena")) == 1
    assert len([a for a in seen if a[0] == "Ravi"]) == 1
    assert "Meena" not in str(other_shop.ok("GET", "/api/access-log"))
    older(admin, "access_log", 1, f"subject = '{meena}'")
    ravi.get(f"/api/customers/{meena}")
    run()
    assert [(a["by"], a["about"]) for a in shop.ok("GET", "/api/access-log") if a["about"]] == [("Ravi", "Meena")]


def test_the_team_leaves_a_trace_as_well(shop, panel):
    business = shop.ok("GET", "/api/business")["id"]
    for _ in range(2):
        panel.ok("GET", f"/api/shops/{business}/changes")
    assert [e["action"] for e in panel.ok("GET", f"/api/log?shop={business}")] == ["Looked at a shop's change history"]
    assert panel.ok("GET", f"/api/log?shop={business}&kind=changes") == []


def test_my_own_data(shop):
    shop.add("ravi")
    found = shop.sign_in("ravi").get("/api/me/data").json()
    assert (found["login"]["name"], found["login"]["role"], len(found["sign_ins"])) == ("Ravi", "Cashier", 1)


@pytest.mark.parametrize("statement", [
    "DELETE FROM access_log", "UPDATE consents SET given = true", "DELETE FROM agreements",
    "UPDATE parties SET erased_at = now()", "UPDATE subscriptions SET erase_on = current_date",
])
def test_the_web_server_cannot_change_the_proof(shop, statement):
    import psycopg

    with psycopg.connect(os.environ["DATABASE_URL"]) as db, pytest.raises(psycopg.errors.InsufficientPrivilege):
        db.execute(statement)
