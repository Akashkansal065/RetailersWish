"""The code from an authenticator app, at the sign-in to a shop."""

import time

from conftest import PASSWORD, run_admin
from fastapi.testclient import TestClient

from app.security import code_at


def turn_on(shop, who=None):
    """The secret, the time step that is used up, and the spare codes."""
    offered = shop.ok("GET", "/api/me/two-steps", who)
    step = int(time.time()) // 30
    body = {"secret": offered["secret"], "code": code_at(offered["secret"], step)}
    assert (who or shop.owner).post("/api/me/two-steps", json={**body, "password": "wrong"}).status_code == 400
    assert (who or shop.owner).post("/api/me/two-steps", json={**body, "password": PASSWORD, "code": "000000x"}).status_code == 400
    return offered["secret"], step, shop.ok("POST", "/api/me/two-steps", who, json={**body, "password": PASSWORD})["spare"]


def sign_in(shop, code, username="anita"):
    return TestClient(shop.app).post("/api/login", json={"shop_code": shop.code, "username": username, "password": PASSWORD, "code": code})


def test_a_code_after_the_password(shop, admin):
    secret, step, spare = turn_on(shop)
    assert sign_in(shop, "").status_code == 428
    assert sign_in(shop, code_at(secret, step)).status_code == 401  # Used already.
    assert sign_in(shop, code_at(secret, step + 1)).status_code == 204
    assert sign_in(shop, code_at(secret, step + 1)).status_code == 401
    assert len(spare) == 8
    assert sign_in(shop, spare[0].upper().replace("-", " ")).status_code == 204
    assert sign_in(shop, spare[0]).status_code == 401  # Each works once.
    assert shop.ok("GET", "/api/me/two-steps") == {"on": True, "spare": 7, "secret": None}
    assert [one["ok"] for one in shop.ok("GET", "/api/sign-ins")][:2] == [False, True]
    # Neither the secret nor the codes are anywhere to be read.
    kept = str(admin.execute("SELECT * FROM two_steps").fetchall()) + str(shop.ok("GET", "/api/changes"))
    assert secret not in kept and spare[1] not in kept
    assert shop.owner.post("/api/me/two-steps/off", json={"password": "wrong"}).status_code == 400
    shop.ok("POST", "/api/me/two-steps/off", json={"password": PASSWORD})
    assert sign_in(shop, "").status_code == 204


def test_guessing_stops(shop):
    secret, step, _ = turn_on(shop)
    assert {sign_in(shop, "123 456").status_code for _ in range(10)} == {401}
    assert sign_in(shop, code_at(secret, step + 1)).status_code == 429


def test_a_lost_phone(shop, other_shop):
    shop.add("ravi")
    turn_on(shop, shop.sign_in("ravi"))
    turn_on(shop)
    ravi = next(one["id"] for one in shop.ok("GET", "/api/users") if one["username"] == "ravi")
    shop.ok("POST", f"/api/users/{ravi}/password", json={"password": PASSWORD})
    assert sign_in(shop, "", "ravi").status_code == 204  # The owner gave a new password.
    assert sign_in(shop, "").status_code == 428
    assert run_admin("reset-password", "--code", shop.code, "--username", "anita").returncode == 0
    assert sign_in(shop, "").status_code == 204
    assert not other_shop.ok("GET", "/api/me/two-steps")["on"]
