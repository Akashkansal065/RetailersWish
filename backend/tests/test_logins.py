from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import PASSWORD, run_admin
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.main import SignedIn


def test_sign_in_and_out(shop):
    me = shop.owner.get("/api/me").json()
    assert (me["username"], me["role"], me["shop_code"]) == ("anita", "owner", shop.code)
    token = shop.owner.cookies["session"]
    assert shop.owner.post("/api/logout").status_code == 204
    copied = TestClient(shop.app, cookies={"session": token})
    assert copied.get("/api/me").status_code == 401


def test_cookie_is_protected(shop, monkeypatch):
    monkeypatch.delenv("INSECURE_COOKIES")
    _, reply = shop.try_sign_in("anita")
    cookie = reply.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and "samesite=strict" in cookie


def test_wrong_details_all_get_the_same_answer(shop):
    replies = [shop.try_sign_in("anita", "wrong password")[1], shop.try_sign_in("nobody")[1]]
    assert {(r.status_code, r.text) for r in replies} == {(401, replies[0].text)}


def test_repeated_wrong_passwords_are_blocked(shop, admin):
    shop.add("ravi")
    for _ in range(10):
        assert shop.try_sign_in("ravi", "wrong password")[1].status_code == 401
    assert shop.try_sign_in("ravi")[1].status_code == 429
    shop.sign_in("anita")
    admin.execute(
        "UPDATE login_failures SET at = at - interval '16 minutes' WHERE code = %s", (shop.code,)
    )
    shop.sign_in("ravi")


def test_expired_session_stops_working(shop, admin):
    admin.execute(
        "UPDATE sessions s SET expires_at = now() FROM businesses b "
        "WHERE b.id = s.business_id AND b.code = %s", (shop.code,)
    )
    assert shop.owner.get("/api/me").status_code == 401


def test_cashier_cannot_do_owner_work(shop):
    ravi = shop.add("ravi")
    cashier = shop.sign_in("ravi")
    store = shop.owner.get("/api/stores").json()[0]["id"]
    assert cashier.get("/api/stores").status_code == 200
    attempts = [
        cashier.get("/api/users"),
        cashier.get("/api/changes"),
        cashier.post("/api/users", json={
            "username": "x1", "name": "X", "role": "owner", "password": PASSWORD}),
        cashier.patch(f"/api/users/{ravi}", json={"role": "owner"}),
        cashier.post(f"/api/users/{ravi}/password", json={"password": PASSWORD}),
        cashier.patch("/api/business", json={"name": "X"}),
        cashier.patch(f"/api/stores/{store}", json={"name": "X"}),
    ]
    assert [reply.status_code for reply in attempts] == [403] * len(attempts)


def test_every_route_needs_a_sign_in(server):
    visitor = TestClient(server)
    public = {"/api/login", "/api/health"}
    for path, methods in server.openapi()["paths"].items():
        if path in public:
            continue
        url = path.replace("{user_id}", "0" * 32).replace("{store_id}", "0" * 32)
        for method in methods:
            assert visitor.request(method, url).status_code == 401, f"{method} {path}"


def test_deactivated_user_is_signed_out(shop):
    ravi = shop.add("ravi")
    cashier = shop.sign_in("ravi")
    assert shop.owner.patch(f"/api/users/{ravi}", json={"active": False}).status_code == 204
    assert cashier.get("/api/me").status_code == 401
    assert shop.try_sign_in("ravi")[1].status_code == 401


def test_password_changes(shop):
    ravi = shop.add("ravi")
    here, elsewhere = shop.sign_in("ravi"), shop.sign_in("ravi")
    wrong = here.post("/api/me/password", json={"current": "nope", "new": "another password"})
    assert wrong.status_code == 400
    right = here.post("/api/me/password", json={"current": PASSWORD, "new": "another password"})
    assert right.status_code == 204
    assert here.get("/api/me").status_code == 200
    assert elsewhere.get("/api/me").status_code == 401

    reset = shop.owner.post(f"/api/users/{ravi}/password", json={"password": "third password"})
    assert reset.status_code == 204
    assert here.get("/api/me").status_code == 401
    shop.sign_in("ravi", "third password")


def test_last_owner_cannot_be_removed(shop):
    anita = shop.owner.get("/api/me").json()["id"]
    for change in ({"active": False}, {"role": "cashier"}):
        assert shop.owner.patch(f"/api/users/{anita}", json=change).status_code == 409
    assert shop.owner.get("/api/me").json()["role"] == "owner"


def test_two_owners_cannot_remove_each_other_at_once(shop, admin):
    anita, vikram = shop.owner.get("/api/me").json()["id"], shop.add("vikram", "owner")
    second = shop.sign_in("vikram")
    with ThreadPoolExecutor() as threads:
        with admin.transaction():  # Anita's request, halfway through removing Vikram.
            admin.execute("UPDATE users SET active = false WHERE id = %s", (vikram,))
            reply = threads.submit(second.patch, f"/api/users/{anita}", json={"active": False})
            with pytest.raises(TimeoutError):
                reply.result(timeout=1)  # Vikram's request has to wait its turn.
        assert reply.result(timeout=10).status_code == 409
    assert shop.owner.get("/api/me").status_code == 200


@pytest.mark.parametrize("body", [
    {"name": None}, {"name": " "}, {"gstin": "NOT-A-GSTIN"},
])
def test_bad_business_details_are_refused(shop, body):
    assert shop.owner.patch("/api/business", json=body).status_code == 422


def test_business_details_can_be_edited(shop):
    edit = {"name": "Sharma Kirana", "gstin": "27abcde1234f1z5"}
    assert shop.owner.patch("/api/business", json=edit).status_code == 204
    saved = shop.owner.get("/api/business").json()
    assert (saved["name"], saved["gstin"]) == ("Sharma Kirana", "27ABCDE1234F1Z5")
    assert shop.owner.patch("/api/business", json={"gstin": None}).status_code == 204
    assert shop.owner.get("/api/business").json()["gstin"] is None


def test_duplicate_username_is_refused(shop, other_shop):
    shop.add("ravi")
    other_shop.add("ravi")
    again = shop.owner.post("/api/users", json={
        "username": "Ravi", "name": "Ravi", "role": "cashier", "password": PASSWORD})
    assert again.status_code == 409


def test_failed_save_is_never_reported_as_success(shop):
    """The commit must happen before the reply, not after it."""
    probe = FastAPI()
    probe.state.pool = shop.app.state.pool

    @probe.get("/save")
    def save(caller: SignedIn):
        caller.db.execute(
            "CREATE TEMP TABLE t (x int UNIQUE DEFERRABLE INITIALLY DEFERRED) ON COMMIT DROP")
        caller.db.execute("INSERT INTO t VALUES (1), (1)")  # Only the commit notices this.
        return "saved"

    browser = TestClient(
        probe, cookies=dict(shop.owner.cookies), raise_server_exceptions=False)
    assert browser.get("/save").status_code == 500


def test_admin_reset_password(shop):
    done = run_admin(
        "reset-password", "--code", shop.code, "--username", "anita", password="recovered one")
    assert done.returncode == 0, done.stderr
    assert shop.owner.get("/api/me").status_code == 401
    shop.sign_in("anita", "recovered one")


def test_admin_refuses_a_taken_code(shop):
    again = run_admin("create-business", "--code", shop.code, "--name", "B",
                      "--owner", "B", "--username", "bb")
    assert again.returncode != 0 and "already taken" in again.stderr
