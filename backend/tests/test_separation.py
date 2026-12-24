"""One business must never see or change another's data."""

import os

import psycopg
import pytest

TABLES = ["businesses", "stores", "roles", "users", "sessions", "change_log"]


def as_app(business_id=None):
    db = psycopg.connect(os.environ["DATABASE_URL"])
    if business_id:
        db.execute("SELECT set_config('app.business_id', %s, true)", (str(business_id),))
    return db


def business_id(shop):
    return shop.owner.get("/api/business").json()["id"]


def test_lists_show_only_own_rows(shop, other_shop):
    other_shop.add("ravi")
    assert [u["username"] for u in shop.owner.get("/api/users").json()] == ["anita"]
    assert len(shop.owner.get("/api/stores").json()) == 1
    seen = {c["row_id"] for c in shop.owner.get("/api/changes?limit=200").json()}
    others = {c["row_id"] for c in other_shop.owner.get("/api/changes?limit=200").json()}
    assert seen and others and not seen & others


def test_other_business_rows_cannot_be_changed(shop, other_shop):
    ravi = other_shop.add("ravi")
    store = other_shop.owner.get("/api/stores").json()[0]["id"]
    assert shop.owner.patch(f"/api/users/{ravi}", json={"name": "X"}).status_code == 404
    reset = shop.owner.post(f"/api/users/{ravi}/password", json={"password": "stolen password"})
    assert reset.status_code == 404
    assert shop.owner.patch(f"/api/stores/{store}", json={"name": "X"}).status_code == 404
    other_shop.sign_in("ravi")
    theirs = other_shop.role("Cashier")
    assert shop.owner.delete(f"/api/roles/{theirs}").status_code == 404
    borrowed = {"username": "x1", "name": "X", "role_id": theirs, "password": "long enough"}
    assert shop.owner.post("/api/users", json=borrowed).status_code == 404


@pytest.mark.parametrize("table", TABLES)
def test_database_hides_everything_until_a_business_is_set(shop, table):
    with as_app() as db:
        assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0


@pytest.mark.parametrize("table", TABLES)
def test_database_shows_one_business_even_without_a_filter(shop, other_shop, table):
    column = "id" if table == "businesses" else "business_id"
    mine = business_id(shop)
    with as_app(mine) as db:
        rows = db.execute(f"SELECT DISTINCT {column}::text FROM {table}").fetchall()
    assert rows == [(mine,)]


def test_database_refuses_a_row_for_another_business(shop, other_shop):
    with as_app(business_id(shop)) as db, pytest.raises(psycopg.errors.InsufficientPrivilege):
        db.execute(
            "INSERT INTO roles (business_id, name) VALUES (%s, 'Spy')", (business_id(other_shop),),
        )


def test_every_table_with_a_business_is_protected(admin):
    """Fails when a later migration adds a table and forgets the rule."""
    unprotected = admin.execute(
        "SELECT c.relname FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid "
        "WHERE c.relkind IN ('r', 'p') AND a.attname = 'business_id' AND NOT c.relrowsecurity"
    ).fetchall()
    assert unprotected == []


def test_business_setting_does_not_leak_to_the_next_request(shop):
    pool = shop.app.state.pool
    shop.owner.get("/api/users")
    for _ in range(12):
        with pool.connection() as db:
            assert db.execute("SELECT count(*) AS n FROM users").fetchone()["n"] == 0


def test_server_refuses_to_start_with_a_powerful_login(monkeypatch):
    from app.db import open_pool

    monkeypatch.setenv("DATABASE_URL", os.environ["ADMIN_DATABASE_URL"])
    with pytest.raises(RuntimeError, match="every business"):
        open_pool()
