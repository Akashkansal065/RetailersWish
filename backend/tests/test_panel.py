import os
import re
import subprocess
import sys
import time
from uuid import uuid4

import psycopg
import pytest
from conftest import BACKEND, PASSWORD
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app import vault
from app.panel import main
from app.panel.core import code_at, matching_step
from app.panel.permissions import ALL, STARTER_ROLES

ID = "00000000-0000-0000-0000-000000000000"
OPEN = {"/api/login", "/api/health"}
ANY_SIGNED_IN = {"/api/logout", "/api/me", "/api/me/password", "/api/me/two-steps"}


def permission_of(route):
    return next((d.call.permissions for d in route.dependant.dependencies if hasattr(d.call, "permissions")), None)


ROUTES = [r for owner in (main.app, *main.ROUTERS) for r in owner.routes
          if isinstance(r, APIRoute) and r.path.startswith("/api/")]
GUARDED = [(method, r.path, permission_of(r)) for r in ROUTES if permission_of(r) for method in r.methods]


def url(path):
    return re.sub(r"\{\w+\}", ID, path)


def shop_id(shop):
    return shop.ok("GET", "/api/me")["business_id"]


# ---- Permissions ----


def test_no_route_was_left_without_a_permission():
    assert {r.path for r in ROUTES if not permission_of(r)} == OPEN | ANY_SIGNED_IN
    assert frozenset().union(*(needed for _, _, needed in GUARDED)) == ALL
    assert all(held <= ALL for held in STARTER_ROLES.values())


def test_every_route_needs_a_sign_in(panel_server):
    visitor = TestClient(panel_server)
    for route in ROUTES:
        for method in route.methods:
            if route.path not in OPEN:
                assert visitor.request(method, url(route.path)).status_code == 401, route.path


@pytest.mark.parametrize("permission", sorted(ALL))
def test_one_permission_opens_only_its_own_routes(panel, permission):
    person = panel.member(permission)
    held = set(person.get("/api/me").json()["permissions"])
    assert held == {permission, permission.replace(".edit", ".view")} & ALL
    for method, path, needed in GUARDED:
        status = person.request(method, url(path), json={}).status_code
        assert (status != 403) == bool(needed & held), f"{method} {path} gave {status}"
        assert status < 500, f"{method} {path} gave {status}"


def test_a_shop_login_does_not_open_the_panel(shop, panel_server):
    token = shop.owner.cookies["session"]
    stranger = TestClient(panel_server, cookies={"panel": token, "session": token})
    assert stranger.get("/api/me").status_code == 401


def test_support_looks_but_does_not_touch(shop, panel):
    viewer = panel.member(*STARTER_ROLES["Viewer"])
    shop_path = f"/api/shops/{shop_id(shop)}"
    assert viewer.get(shop_path).json()["code"] == shop.code
    assert viewer.post(f"{shop_path}/block", json={"reason": "x"}).status_code == 403
    assert viewer.get("/api/keys").status_code == 403
    numbers = panel.member("shops.list.view").get("/api/overview").json()
    assert "received" not in numbers and "problems" not in numbers


def test_nobody_gives_or_takes_over_more_than_they_have(panel):
    person = panel.member("team.people.edit", "team.roles.edit")
    owner = panel.ok("GET", "/api/me")["id"]
    role = next(r["id"] for r in panel.ok("GET", "/api/roles") if r["is_owner"])
    refused = [
        person.post("/api/roles", json={"name": uuid4().hex, "permissions": ["service.keys.edit"]}),
        person.post("/api/people", json={"username": "x1", "name": "X", "role_id": role, "password": PASSWORD}),
        person.post(f"/api/people/{owner}/password", json={"password": "taken over"}),
        person.patch(f"/api/people/{owner}", json={"name": "X", "role_id": role, "active": False}),
    ]
    assert [r.status_code for r in refused] == [403] * 4


# ---- The team's log ----


def test_everything_the_team_changes_is_in_the_log(shop, panel):
    business = shop_id(shop)
    panel.ok("POST", f"/api/shops/{business}/block", json={"reason": "Not paid"})
    entry = panel.ok("GET", f"/api/log?shop={business}")[0]
    assert (entry["by"], entry["action"], entry["details"]) == ("Mayank", "Blocked a shop", {"reason": "Not paid"})
    with psycopg.connect(os.environ["PANEL_DATABASE_URL"]) as db, pytest.raises(psycopg.errors.InsufficientPrivilege):
        db.execute("DELETE FROM panel_log")


def test_a_change_that_forgets_the_log_is_undone(panel, monkeypatch):
    from app.panel.core import Member

    monkeypatch.setattr(Member, "log", lambda *args, **more: None)
    browser = TestClient(panel.app, cookies=dict(panel.owner.cookies), raise_server_exceptions=False)
    name = uuid4().hex
    assert browser.post("/api/plans", json={"name": name}).status_code == 500
    assert name not in [p["name"] for p in panel.ok("GET", "/api/plans")["plans"]]


# ---- Shops and their people ----


def test_blocking_a_shop(shop, panel):
    path = f"/api/shops/{shop_id(shop)}"
    panel.ok("POST", f"{path}/block", json={"reason": "Not paid"})
    assert shop.owner.get("/api/me").status_code == 401
    refused = shop.try_sign_in("anita")[1]
    assert refused.status_code == 403 and "Reason: Not paid." in refused.json()["detail"]
    assert "Not paid" not in shop.try_sign_in("anita", "wrong password")[1].text
    panel.ok("POST", f"{path}/unblock")
    assert shop.owner.get("/api/me").status_code == 200


def test_closing_and_reopening_a_shop(shop, panel):
    path = f"/api/shops/{shop_id(shop)}"
    panel.ok("POST", f"{path}/close", json={"reason": "They asked"})
    assert shop.try_sign_in("anita")[1].status_code == 403
    assert panel.owner.post(f"{path}/unblock").status_code == 409
    panel.ok("POST", f"{path}/reopen")
    shop.sign_in("anita")


def test_a_shop_cannot_undo_a_block(shop, panel):
    ravi = shop.add("ravi")
    browser = shop.sign_in("ravi")
    panel.ok("POST", f"/api/users/{ravi}/block", json={"reason": "Misuse"})
    assert browser.get("/api/me").status_code == 401
    shop.ok("PATCH", f"/api/users/{ravi}", json={"active": True})
    assert shop.try_sign_in("ravi")[1].status_code == 403
    with shop.app.state.pool.connection() as db, pytest.raises(psycopg.errors.InsufficientPrivilege):
        db.execute("UPDATE users SET blocked_reason = NULL")
    panel.ok("POST", f"/api/users/{ravi}/unblock")
    shop.sign_in("ravi")


def test_removing_people(shop, panel):
    ravi = shop.add("ravi")
    panel.ok("DELETE", f"/api/users/{ravi}")
    assert panel.owner.delete(f"/api/users/{ravi}").status_code == 404
    anita = shop.ok("GET", "/api/me")["id"]
    assert panel.owner.delete(f"/api/users/{anita}").status_code == 409
    people = panel.ok("GET", f"/api/users?shop={shop_id(shop)}")
    assert [(p["name"], bool(p["removed_at"])) for p in people] == [("Anita", False), ("Ravi", True)]


def test_the_list_shows_use_but_the_panel_cannot_read_what_a_shop_sells(shop, panel):
    soap = shop.item("Soap", 5000)
    shop.sell((soap, 1000))
    row = panel.ok("GET", f"/api/shops/{shop_id(shop)}")
    assert (row["users"], row["items"], row["bills"], row["recent_bills"]) == (1, 1, 1, 1)
    for table in ("documents", "items", "parties", "money_entries"):
        with (
            psycopg.connect(os.environ["PANEL_DATABASE_URL"]) as db,
            pytest.raises(psycopg.errors.InsufficientPrivilege),
        ):
            db.execute(f"SELECT 1 FROM {table}")


def test_adding_a_shop_from_the_panel(server, panel):
    code = f"added-{uuid4().hex[:8]}"
    body = {"name": "Added", "code": code, "owner": "Om", "username": "om", "password": PASSWORD}
    panel.ok("POST", "/api/shops", json=body)
    assert panel.owner.post("/api/shops", json=body).status_code == 409
    browser = TestClient(server)
    assert browser.post("/api/login", json={
        "shop_code": code, "username": "om", "password": PASSWORD}).status_code == 204
    me = browser.get("/api/me").json()
    assert me["new_password_due"] and me["subscription"]["trial"]


def test_announcements_reach_every_shop(shop, panel):
    text = f"Maintenance {uuid4().hex}"
    added = panel.ok("POST", "/api/announcements", json={
        "text": text, "starts_at": "2020-01-01T00:00:00Z", "ends_at": "2099-01-01T00:00:00Z"})
    assert text in [n["text"] for n in shop.ok("GET", "/api/me")["notices"]]
    panel.ok("DELETE", f"/api/announcements/{added['id']}")
    assert text not in [n["text"] for n in shop.ok("GET", "/api/me")["notices"]]


# ---- Keys ----


def test_keys_are_encrypted_and_never_shown(panel, admin):
    value = f"very-secret-{uuid4().hex}"
    panel.ok("PUT", "/api/keys/gsp.client_secret", json={"value": value})
    stored = admin.execute("SELECT value FROM service_keys WHERE name = 'gsp.client_secret'").fetchone()[0]
    assert value.encode() not in stored and vault.decrypt("gsp.client_secret", stored) == value
    shown = panel.owner.get("/api/keys").text
    assert value not in shown and f"…{value[-4:]}" in shown
    assert value not in panel.owner.get("/api/log").text
    with pytest.raises(vault.NoSecretsKey):
        vault.decrypt("gsp.client_id", stored)  # One key's value cannot stand in for another.
    panel.ok("DELETE", "/api/keys/gsp.client_secret")
    assert panel.owner.put("/api/keys/unknown", json={"value": "x"}).status_code == 404


def test_without_a_secrets_key_nothing_is_saved_in_the_open(panel, monkeypatch):
    monkeypatch.setenv("SECRETS_KEY", "")
    assert panel.owner.put("/api/keys/gsp.name", json={"value": "x"}).status_code == 500
    assert panel.ok("GET", "/api/keys")["ready"] is False


def test_changing_the_secrets_key(monkeypatch):
    sealed = vault.encrypt("gsp.name", "Provider")
    monkeypatch.setenv("SECRETS_KEY", "22" * 32 + "," + "11" * 32)
    assert vault.decrypt("gsp.name", sealed) == "Provider"
    fresh = vault.encrypt("gsp.name", "Provider")
    monkeypatch.setenv("SECRETS_KEY", "22" * 32)
    assert vault.decrypt("gsp.name", fresh) == "Provider"
    with pytest.raises(vault.NoSecretsKey):
        vault.decrypt("gsp.name", sealed)


def test_the_command_that_encrypts_again(panel):
    panel.ok("PUT", "/api/keys/gsp.address", json={"value": "https://gsp.example"})
    done = subprocess.run([sys.executable, "-m", "app.admin", "change-secrets-key"], cwd=BACKEND, check=False,
                          capture_output=True, text=True, env={**os.environ, "SECRETS_KEY": "11" * 32})
    assert done.returncode == 0, done.stderr


# ---- Signing in ----


def test_codes_match_the_standard():
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # From RFC 6238, appendix B.
    assert [code_at(secret, at // 30) for at in (59, 1111111109, 20000000000)] == ["287082", "081804", "353130"]


def test_a_code_from_the_phone_is_needed_once_it_is_on(panel):
    person = panel.member("shops.list.view")
    username = person.get("/api/me").json()["username"]
    secret = person.get("/api/me/two-steps").json()["secret"]
    step = int(time.time()) // 30
    body = {"password": PASSWORD, "secret": secret, "code": "000000"}
    assert person.post("/api/me/two-steps", json=body).status_code == 400
    assert person.post("/api/me/two-steps", json={**body, "code": code_at(secret, step)}).status_code == 204
    assert panel.try_sign_in(username)[1].status_code == 428
    assert panel.try_sign_in(username, "wrong password")[1].status_code == 401
    used = panel.try_sign_in(username, code=code_at(secret, step))[1]
    assert used.status_code == 401 and "used before" in used.json()["detail"]
    panel.sign_in(username, code=code_at(secret, step + 1))
    assert matching_step(secret, "not a number", 0) is None


def test_wrong_passwords_are_blocked(panel):
    person = panel.member("shops.list.view").get("/api/me").json()["username"]
    assert [panel.try_sign_in(person, "wrong password")[1].status_code for _ in range(11)] == [401] * 10 + [429]


def test_the_last_owner_stays(panel):
    me = panel.ok("GET", "/api/me")["id"]
    role = next(r["id"] for r in panel.ok("GET", "/api/roles") if r["is_owner"])
    others = [p["id"] for p in panel.ok("GET", "/api/people") if p["role_id"] == role and p["active"] and p["id"] != me]
    for one in others:
        panel.ok("PATCH", f"/api/people/{one}", json={"name": "Mayank", "role_id": role, "active": False})
    refused = panel.owner.patch(f"/api/people/{me}", json={"name": "M", "role_id": role, "active": False})
    assert refused.status_code == 409


def test_each_server_refuses_the_other_ones_login(monkeypatch):
    from app.db import open_pool

    with pytest.raises(RuntimeError, match="every business"):
        open_pool("PANEL_DATABASE_URL", "retailerswish_app")
    with pytest.raises(RuntimeError, match="every business"):
        open_pool("DATABASE_URL", "retailerswish_panel")
