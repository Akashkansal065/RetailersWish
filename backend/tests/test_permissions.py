import re

import pytest
from conftest import PASSWORD
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app import main
from app.main import app
from app.permissions import ALL, HISTORY_NEEDS

NO_SIGN_IN = {"/api/login", "/api/health", "/api/shop/{code}", "/api/shop/{code}/orders",
              "/api/sign-up", "/api/razorpay", "/api/codes", "/api/codes/{code_id}", "/api/proof",
              "/api/login/proof", "/api/google", "/api/google/back", "/api/privacy", "/api/privacy/{code}",
              "/api/privacy/{code}/requests", "/api/bill-link/{token}", "/api/statement-link/{token}", "/api/statement-link/{token}/goods", "/api/statement-link/{token}/orders", "/api/shop/{code}/photos/{item_id}",
              "/api/shop/{code}/orders/{order_id}", "/api/shop/{code}/orders/{order_id}/pay"}
ANY_SIGNED_IN = {"/api/logout", "/api/me", "/api/me/password", "/api/me/pay", "/api/help",
                 "/api/help/{ticket}", "/api/help/{ticket}/close", "/api/screen-problem",
                 "/api/me/login", "/api/me/codes", "/api/me/addresses", "/api/me/addresses/remove",
                 "/api/me/data", "/api/privacy-terms", "/api/me/summary", "/api/me/leave", "/api/me/leave/{request_id}", "/api/me/clock", "/api/me/two-steps", "/api/me/two-steps/off",
                 "/api/me/alerts", "/api/me/alerts/off", "/api/me/alerts/test"}
ID = "00000000-0000-0000-0000-000000000000"


def permission_of(route):
    calls = [d.call for d in route.dependant.dependencies]
    return next((c.permissions for c in calls if hasattr(c, "permissions")), None)


ROUTES = [
    route for owner in (app, *main.ROUTERS) for route in owner.routes if isinstance(route, APIRoute)
]
GUARDED = [
    (method, route.path, permission_of(route))
    for route in ROUTES if permission_of(route) for method in sorted(route.methods)
]


def url(path):
    return re.sub(r"\{\w+\}", ID, path)


def staff_with(shop, *permissions):
    """A person whose role has exactly these permissions."""
    shop.new_role("Special", *permissions)
    shop.add("special", "Special")
    return shop.sign_in("special")


def new_user(shop, role, username="x1"):
    return {"username": username, "name": "X", "role_id": shop.role(role), "password": PASSWORD}


def test_the_lists_above_cover_the_whole_server():
    published = {
        (method.upper(), path) for path, methods in app.openapi()["paths"].items()
        for method in methods
    }
    assert {(method, r.path) for r in ROUTES for method in r.methods} == published
    assert len(published) > 40


def test_no_route_was_left_without_a_permission():
    open_routes = {r.path for r in ROUTES if not permission_of(r)}
    assert open_routes == NO_SIGN_IN | ANY_SIGNED_IN


def test_every_permission_guards_something():
    # These change what a route shows or records, and have their own tests.
    inside_routes = {"billing.discounts.edit", "help.requests.view"}
    assert frozenset().union(*(needed for _, _, needed in GUARDED)) == ALL - inside_routes


def test_every_route_needs_a_sign_in(server):
    visitor = TestClient(server)
    for route in ROUTES:
        for method in route.methods:
            if route.path not in NO_SIGN_IN:
                assert visitor.request(method, url(route.path)).status_code == 401, route.path


@pytest.mark.parametrize("permission", sorted(ALL))
def test_one_permission_opens_only_its_own_routes(shop, permission):
    person = staff_with(shop, permission)
    held = set(person.get("/api/me").json()["permissions"])
    assert held == {permission, permission.replace(".edit", ".view")} & ALL
    for method, path, needed in GUARDED:
        status = person.request(method, url(path), json={}).status_code
        assert (status != 403) == bool(needed & held), f"{method} {path} gave {status}"


def test_new_business_has_starter_roles(shop):
    roles = {r["name"]: set(r["permissions"]) for r in shop.owner.get("/api/roles").json()}
    assert set(roles) == {"Owner", "Manager", "Cashier", "Accountant"}
    assert roles["Owner"] == ALL
    assert not any(p.startswith(("staff", "history")) for p in roles["Cashier"])


def test_role_change_works_at_once(shop):
    shop.add("ravi")
    cashier = shop.sign_in("ravi")
    role = f"/api/roles/{shop.role('Cashier')}"
    assert cashier.get("/api/stores").status_code == 200
    assert shop.owner.patch(role, json={"permissions": []}).status_code == 204
    assert cashier.get("/api/stores").status_code == 403


def test_history_hides_data_from_tabs_you_cannot_open(shop):
    shop.owner.patch("/api/business", json={"name": "New name"})
    shop.add("ravi")
    person = staff_with(shop, "history.changes.view", "business.details.view")
    seen = {c["table_name"] for c in person.get("/api/changes?limit=200").json()}
    assert seen == {"businesses"}


def test_every_logged_table_has_a_history_permission(admin):
    logged = admin.execute(
        "SELECT tgrelid::regclass::text FROM pg_trigger WHERE tgname = 'log_change'").fetchall()
    assert {table for (table,) in logged} == set(HISTORY_NEEDS)
    assert set().union(*HISTORY_NEEDS.values()) <= ALL


def test_manager_cannot_reach_above_their_own_access(shop):
    anita = shop.owner.get("/api/me").json()["id"]
    maya = shop.add("maya", "Manager")
    asha = shop.add("asha", "Accountant")  # Can see the history, which a manager cannot.
    ravi = shop.add("ravi")
    manager = shop.sign_in("maya")
    refused = [
        manager.post("/api/users", json=new_user(shop, "Owner")),
        manager.post("/api/users", json=new_user(shop, "Accountant")),
        manager.patch(f"/api/users/{maya}", json={"role_id": shop.role("Owner")}),
        manager.patch(f"/api/users/{ravi}", json={"role_id": shop.role("Accountant")}),
        manager.patch(f"/api/users/{anita}", json={"active": False}),
        manager.post(f"/api/users/{anita}/password", json={"password": "taken over"}),
        manager.post(f"/api/users/{asha}/password", json={"password": "taken over"}),
    ]
    assert [r.status_code for r in refused] == [403] * len(refused)
    assert manager.post("/api/users", json=new_user(shop, "Cashier")).status_code == 201
    assert manager.patch(f"/api/users/{ravi}", json={"active": False}).status_code == 204


def test_role_editor_cannot_hand_out_more_than_they_have(shop):
    person = staff_with(shop, "staff.roles.edit", "stores.list.view")
    own, manager = shop.role("Special"), shop.role("Manager")
    refused = [
        person.patch(f"/api/roles/{own}", json={"permissions": sorted(ALL)}),
        person.post("/api/roles", json={"name": "Boss", "permissions": ["history.changes.view"]}),
        person.patch(f"/api/roles/{manager}", json={"permissions": []}),
        person.delete(f"/api/roles/{manager}"),
    ]
    assert [r.status_code for r in refused] == [403] * len(refused)
    allowed = person.post("/api/roles", json={"name": "Helper", "permissions": ["stores.list.view"]})
    assert allowed.status_code == 201


def test_owner_role_is_fixed(shop):
    owner = f"/api/roles/{shop.role('Owner')}"
    assert shop.owner.patch(owner, json={"permissions": []}).status_code == 409
    assert shop.owner.patch(owner, json={"name": "X"}).status_code == 409
    assert shop.owner.delete(owner).status_code == 409


def test_role_rules(shop):
    shop.add("ravi")
    assert shop.owner.delete(f"/api/roles/{shop.role('Cashier')}").status_code == 409
    assert shop.owner.delete(f"/api/roles/{shop.role('Accountant')}").status_code == 204
    same = shop.owner.post("/api/roles", json={"name": "cashier", "permissions": []})
    assert same.status_code == 409
    unknown = shop.owner.post("/api/roles", json={"name": "Y", "permissions": ["rockets.fly"]})
    assert unknown.status_code == 422


def test_role_changes_are_in_the_history(shop):
    cashier = shop.role("Cashier")
    shop.owner.patch(f"/api/roles/{cashier}", json={"permissions": ["stores.list.view"]})
    entry = shop.owner.get("/api/changes?limit=1").json()[0]
    assert (entry["table_name"], entry["by"]) == ("roles", "Anita")
    assert "billing.counter.edit" in entry["before"]["permissions"]
    assert entry["after"] == {"permissions": ["stores.list.view"]}
