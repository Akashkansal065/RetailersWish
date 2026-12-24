import hashlib
import hmac
import json
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest
from conftest import PASSWORD
from fastapi.testclient import TestClient

from app import billing, razorpay
from app.core import today

SECRET = "webhook secret for tests"


def day(offset):
    return str(today() + timedelta(days=offset))


@pytest.fixture
def plans(panel):
    """Two plans that nobody else's test uses."""
    end = uuid4().hex[:6]
    small = panel.ok("POST", "/api/plans", json={
        "name": f"Small {end}", "price_month": 50_000, "price_year": 500_000, "max_users": 2, "max_stores": 1,
        "left_out": ["money.accounts", "reports.books"]})["id"]
    large = panel.ok("POST", "/api/plans", json={"name": f"Large {end}", "price_month": 100_000})["id"]
    return small, large


def put_on(panel, shop, plan, ends_on, trial=False):
    panel.ok("PATCH", f"/api/shops/{shop_id(shop)}/subscription",
             json={"plan_id": plan, "trial": trial, "ends_on": ends_on})


def shop_id(shop):
    return shop.owner.get("/api/me").json()["business_id"]


@pytest.fixture
def pay_page(panel, monkeypatch):
    """Razorpay, as far as our server can tell."""
    for name, value in (("key_id", "rzp_test_abc"), ("key_secret", "s3cret s3cret"), ("webhook_secret", SECRET)):
        panel.ok("PUT", f"/api/keys/razorpay.{name}", json={"value": value})
    links = {}

    def call(keys, method, path, body=None):
        assert keys == ["rzp_test_abc", "s3cret s3cret"]
        if method == "POST":
            link = {"id": f"plink_{uuid4().hex[:14]}", "status": "created", "amount_paid": 0, "payments": None, **body}
            link["short_url"] = f"https://rzp.io/i/{link['id']}"
            links[link["id"]] = link
            return link
        link = links.get(path.removeprefix("payment_links/"))
        if not link:
            raise razorpay.RazorpayProblem("The id provided does not exist")
        return link

    monkeypatch.setattr(razorpay, "call", call)
    return links


def pay(links):
    link = list(links.values())[-1]
    link |= {"status": "paid", "amount_paid": link["amount"], "payments": [{"payment_id": "pay_1"}]}
    return link


def webhook(server, link, secret=SECRET, event="payment_link.paid"):
    body = json.dumps({"event": event, "payload": {
        "payment_link": {"entity": link}, "payment": {"entity": {"id": "pay_1"}}}}).encode()
    signature = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return TestClient(server).post("/api/razorpay", content=body, headers={"X-Razorpay-Signature": signature})


# ---- Signing up ----


def sign_up(server, **more):
    body = {"shop": "New Shop", "code": f"new-{uuid4().hex[:10]}", "name": "Neha", "phone": "98110 22222",
            "username": "neha", "password": PASSWORD, "agreed": True, **more}
    return body, TestClient(server).post("/api/sign-up", json=body)


@pytest.fixture
def clean_sign_ups(admin):
    yield
    admin.execute("DELETE FROM sign_ups")
    admin.execute("UPDATE service_settings SET sign_up = 'open', trial_days = 14, grace_days = 7, seller_gstin = NULL")


def test_a_shop_signs_itself_up_and_starts_a_trial(server, clean_sign_ups):
    body, reply = sign_up(server)
    assert (reply.status_code, reply.json()) == (201, {"waiting": False})
    browser = TestClient(server)
    assert browser.post("/api/login", json={
        "shop_code": body["code"], "username": "neha", "password": PASSWORD}).status_code == 204
    me = browser.get("/api/me").json()
    assert (me["role"], me["subscription"]["state"], me["subscription"]["days_left"]) == ("Owner", "active", 14)
    assert me["subscription"]["trial"] and me["subscription"]["ends_on"] == day(13)
    assert {r["name"] for r in browser.get("/api/roles").json()} == {"Owner", "Manager", "Cashier", "Accountant"}
    assert sign_up(server, code=body["code"])[1].status_code == 409


def test_sign_up_can_wait_for_approval_or_be_closed(server, panel, clean_sign_ups, admin):
    admin.execute("UPDATE service_settings SET sign_up = 'approval'")
    body, reply = sign_up(server)
    assert reply.json() == {"waiting": True}
    login = {"shop_code": body["code"], "username": "neha", "password": PASSWORD}
    refused = TestClient(server).post("/api/login", json=login)
    assert refused.status_code == 403 and "waiting for approval" in refused.json()["detail"]
    shop = next(s for s in panel.ok("GET", "/api/shops") if s["code"] == body["code"])
    assert shop["standing"] == "waiting" and shop["contact_phone"] == "98110 22222"
    panel.ok("POST", f"/api/shops/{shop['id']}/unblock")
    assert TestClient(server).post("/api/login", json=login).status_code == 204
    admin.execute("UPDATE service_settings SET sign_up = 'closed'")
    assert sign_up(server)[1].status_code == 403


def test_one_address_cannot_open_many_shops(server, clean_sign_ups):
    assert [sign_up(server)[1].status_code for _ in range(6)] == [201] * 5 + [429]


def test_an_existing_shop_cannot_be_turned_into_a_trial(shop, server):
    with server.state.pool.connection() as db:
        db.execute("SELECT start_trial(%s, '', '')", (shop_id(shop),))
    assert shop.owner.get("/api/me").json()["subscription"]["state"] == "free"


# ---- What the plan allows ----


def test_a_plan_leaves_out_tabs_even_for_the_owner(shop, panel, plans):
    assert shop.owner.get("/api/accounts").status_code == 200
    put_on(panel, shop, plans[0], day(10))
    refused = shop.owner.get("/api/accounts")
    assert (refused.status_code, refused.json()["detail"]) == (402, "Your plan does not include this")
    assert "money.accounts.view" not in shop.owner.get("/api/me").json()["permissions"]
    assert "accounts" not in shop.owner.get("/api/permissions").json()["money"]["tabs"]
    assert shop.owner.get("/api/items").status_code == 200


def test_roles_can_still_be_changed_on_a_small_plan(shop, panel, plans):
    """The Accountant role holds tabs that the plan leaves out. They stay in the role."""
    put_on(panel, shop, plans[0], day(10))
    role = shop.role("Accountant")
    held = next(r for r in shop.owner.get("/api/roles").json() if r["id"] == role)["permissions"]
    assert "money.accounts.view" in held
    shop.ok("PATCH", f"/api/roles/{role}", json={"name": "Accounts", "permissions": held})


def test_a_plan_limits_people_and_stores(shop, panel, plans):
    put_on(panel, shop, plans[0], day(10))
    ravi = shop.add("ravi")
    third = {"username": "meena", "name": "Meena", "role_id": shop.role("Cashier"), "password": PASSWORD}
    refused = shop.owner.post("/api/users", json=third)
    assert refused.status_code == 402 and "room for 2 people" in refused.json()["detail"]
    shop.ok("PATCH", f"/api/users/{ravi}", json={"active": False})
    shop.ok("POST", "/api/users", json=third)
    assert shop.owner.patch(f"/api/users/{ravi}", json={"active": True}).status_code == 402
    assert shop.owner.post("/api/stores", json={"name": "Second"}).status_code == 402


def test_every_plan_keeps_what_a_shop_needs(panel):
    reply = panel.owner.post("/api/plans", json={"name": uuid4().hex, "left_out": ["billing.counter"]})
    assert reply.status_code == 422


# ---- The end ----


def test_after_the_days_of_grace_a_shop_can_look_but_not_change(shop, panel, plans):
    soap = shop.item("Soap", 5000)
    put_on(panel, shop, plans[1], day(-7))
    assert shop.owner.get("/api/me").json()["subscription"]["state"] == "grace"
    shop.ok("PATCH", "/api/business", json={"name": "Still open"})

    put_on(panel, shop, plans[1], day(-8))
    me = shop.owner.get("/api/me").json()
    assert me["subscription"]["state"] == "ended"
    assert [p for p in me["permissions"] if p.endswith(".edit")] == [
        "privacy.breaches.edit", "privacy.notice.edit", "privacy.requests.edit", "staff.signins.edit",
        "subscription.plan.edit"]
    assert shop.owner.patch("/api/business", json={"name": "X"}).status_code == 402
    assert shop.owner.get("/api/items").json()[0]["id"] == soap["id"]
    assert shop.owner.post("/api/help", json={
        "id": str(uuid4()), "subject": "Please help", "text": "We want to renew"}).status_code == 204


def test_bills_from_before_the_end_still_arrive(shop, panel, plans):
    soap = shop.item("Soap", 5000)
    before = shop.bill((soap, 1000), at=datetime.now(UTC) - timedelta(days=2))
    after = shop.bill((soap, 1000))
    put_on(panel, shop, plans[1], day(-8))
    first, second = shop.send(before, after)
    assert first == "saved" and "subscription has ended" in second
    put_on(panel, shop, plans[1], day(5))
    assert shop.send(before, after) == ["already_saved", "saved"]


def test_a_closed_shop_has_no_online_page(shop, panel, plans):
    shop.ok("PATCH", "/api/business", json={"online": "all"})
    page = f"/api/shop/{shop.code}"
    assert TestClient(shop.app).get(page).status_code == 200
    put_on(panel, shop, plans[1], day(-30))
    assert TestClient(shop.app).get(page).status_code == 404


# ---- Paying ----


def test_the_new_last_day(monkeypatch):
    monkeypatch.setattr(billing, "today", lambda: date(2027, 1, 31))
    small = {"id": 1, "price_month": 50_000, "price_year": None}
    large = {"id": 2, "price_month": None, "price_year": 1_200_000}

    def end(ends_on, old=small, new=small, months=1, trial=False):
        return str(billing.new_end(
            date.fromisoformat(ends_on), trial, billing.worth(old, []), billing.worth(new, []), months))

    assert end("2027-02-10") == "2027-03-10"  # early renewal keeps the days that are left
    assert end("2027-01-31") == "2027-02-28"
    assert end("2026-11-01") == "2027-02-28"  # after a break, from today on
    assert end("2027-02-19", new=large, months=12) == "2028-02-09"  # 20 days are worth 10
    assert end("2027-02-09", old=large) == "2027-03-19"  # 10 days are worth 20
    assert end("2027-02-19", new=large, months=12, trial=True) == "2028-02-19"


def test_paying_online(shop, panel, plans, pay_page):
    put_on(panel, shop, plans[1], day(9), trial=True)
    seen = shop.ok("GET", "/api/subscription")
    assert seen["can_pay_online"] and plans[1] in [p["id"] for p in seen["plans"]]
    choice = {"plan_id": plans[0], "months": 12}
    offer = shop.ok("POST", "/api/subscription/quote", json=choice)
    assert offer["amount"] == 500_000 and offer["ends_on"] > day(370)
    link = shop.ok("POST", "/api/subscription/pay", json=choice)["link"]
    assert link.startswith("https://rzp.io/")
    assert shop.ok("POST", "/api/subscription/check") == {"paid": 0}
    pay(pay_page)
    assert shop.ok("POST", "/api/subscription/check") == {"paid": 1}
    assert shop.ok("POST", "/api/subscription/check") == {"paid": 0}
    now = shop.ok("GET", "/api/subscription")
    assert (now["plan_id"], now["trial"], now["ends_on"]) == (plans[0], False, offer["ends_on"])
    payment = now["payments"][0]
    assert payment["state"] == "paid" and payment["number"].startswith("RW/")
    assert (payment["invoice"]["taxable"], payment["invoice"]["cgst"]) == (500_000, 0)  # no GSTIN yet


def test_razorpay_calls_when_the_browser_was_closed(shop, panel, plans, pay_page):
    put_on(panel, shop, plans[0], day(0))
    shop.ok("POST", "/api/subscription/pay", json={"plan_id": plans[0], "months": 1})
    link = pay(pay_page)
    assert webhook(shop.app, link, secret="someone else's").status_code == 400
    assert webhook(shop.app, link, event="payment_link.cancelled").status_code == 204
    assert shop.ok("GET", "/api/subscription")["ends_on"] == day(0)
    assert [webhook(shop.app, link).status_code for _ in range(2)] == [204, 204]
    now = shop.ok("GET", "/api/subscription")
    assert now["ends_on"] == str(billing.add_months(today(), 1)) and len(now["payments"]) == 1
    assert webhook(shop.app, {**link, "id": "plink_unknown"}).status_code == 204


def test_a_lost_link_does_not_hold_up_a_paid_one(shop, panel, plans, pay_page):
    put_on(panel, shop, plans[0], day(0))
    for _ in range(2):
        shop.ok("POST", "/api/subscription/pay", json={"plan_id": plans[0], "months": 1})
    paid, lost = pay_page
    del pay_page[lost]
    assert shop.owner.post("/api/subscription/check").status_code == 424
    pay(pay_page)
    assert paid in pay_page and shop.ok("POST", "/api/subscription/check") == {"paid": 1}


def test_a_plan_that_is_too_small_cannot_be_bought(shop, panel, plans, pay_page):
    for name in ("ravi", "meena"):
        shop.add(name)
    put_on(panel, shop, plans[1], day(3))
    refused = shop.owner.post("/api/subscription/pay", json={"plan_id": plans[0], "months": 1})
    assert refused.status_code == 409 and "you have 3" in refused.json()["detail"]


def test_the_invoice_shows_gst_once_we_have_a_gstin(shop, panel, plans, admin, clean_sign_ups):
    admin.execute("UPDATE service_settings SET seller_gstin = '27ABCDE1234F1Z5'")
    shop.ok("PATCH", "/api/business", json={"gstin": "29ABCDE1234F1Z5"})
    put_on(panel, shop, plans[0], day(0))
    body = {"id": str(uuid4()), "plan_id": plans[0], "months": 1, "amount": 118_000, "method": "upi", "reference": "UTR 1"}
    saved = panel.ok("POST", f"/api/shops/{shop_id(shop)}/payments", json=body)
    assert panel.owner.post(f"/api/shops/{shop_id(shop)}/payments", json=body).status_code == 409
    invoice = shop.ok("GET", "/api/subscription")["payments"][0]["invoice"]
    assert (invoice["taxable"], invoice["igst"], invoice["cgst"]) == (100_000, 18_000, 0)
    second = panel.ok("POST", f"/api/shops/{shop_id(shop)}/payments", json={**body, "id": str(uuid4())})
    assert int(second["number"][-5:]) == int(saved["number"][-5:]) + 1


def test_only_some_people_see_and_pay(shop, panel, plans):
    shop.add("ravi")
    assert shop.sign_in("ravi").get("/api/subscription").status_code == 403
    shop.add("asha", "Accountant")
    accountant = shop.sign_in("asha")
    assert accountant.get("/api/subscription").status_code == 200
    assert accountant.post("/api/subscription/check").status_code == 403


def test_the_web_server_cannot_read_keys_of_the_panel_or_other_shops(shop, other_shop, server):
    with server.state.pool.connection() as db:
        for table in ("subscriptions", "plan_payments", "sign_ins", "tickets", "ticket_messages"):
            assert db.execute(f"SELECT count(*) AS n FROM {table}").fetchone()["n"] == 0
    for table in ("panel_users", "panel_sessions", "panel_log", "error_log", "shop_notes"):
        with server.state.pool.connection() as db, pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute(f"SELECT 1 FROM {table}")
