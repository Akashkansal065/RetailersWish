import json
import os

import psycopg
import pytest

from app import backup


def test_changes_say_who_what_and_when(shop):
    ravi = shop.add("ravi")
    shop.owner.patch(f"/api/users/{ravi}", json={"name": "Ravi K", "role_id": shop.role("Cashier")})
    newest, created = shop.owner.get("/api/changes?limit=2").json()
    assert newest["by"] == "Anita" and newest["row_id"] == ravi and newest["at"]
    assert (newest["action"], newest["before"], newest["after"]) == (
        "update", {"name": "Ravi"}, {"name": "Ravi K"})
    assert created["action"] == "insert" and created["after"]["username"] == "ravi"


def test_setup_is_logged_as_support(shop):
    assert {c["by"] for c in shop.owner.get("/api/changes").json()} == {"RetailersWish support"}


def test_password_change_is_logged_without_the_password(shop):
    ravi = shop.add("ravi")
    shop.owner.post(f"/api/users/{ravi}/password", json={"password": "another password"})
    history = shop.owner.get("/api/changes").json()
    assert history[0]["after"] == {"password": "changed"}
    assert "argon2" not in json.dumps(history) and "password_hash" not in json.dumps(history)


def test_a_change_that_failed_leaves_no_entry(shop):
    anita = shop.owner.get("/api/me").json()["id"]
    before = shop.owner.get("/api/changes").json()
    assert shop.owner.patch(f"/api/users/{anita}", json={"active": False}).status_code == 409
    assert shop.owner.get("/api/changes").json() == before


def test_history_pages(shop):
    for number in range(5):
        shop.owner.patch("/api/business", json={"name": f"Name {number}"})
    everything = [c["id"] for c in shop.owner.get("/api/changes").json()]
    first = [c["id"] for c in shop.owner.get("/api/changes?limit=3").json()]
    rest = [c["id"] for c in shop.owner.get(f"/api/changes?before_id={first[-1]}").json()]
    assert first + rest == everything


@pytest.mark.parametrize("statement", [
    "UPDATE change_log SET after = NULL", "DELETE FROM change_log", "TRUNCATE change_log",
    """INSERT INTO change_log (business_id, action, table_name, row_id)
    SELECT id, 'update', 'users', id FROM businesses""",
    "ALTER TABLE users DISABLE TRIGGER log_change",
])
def test_the_web_server_cannot_touch_the_history(shop, statement):
    with (
        psycopg.connect(os.environ["DATABASE_URL"]) as db,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        db.execute(statement)


@pytest.mark.parametrize("statement", [
    "UPDATE change_log SET after = NULL", "DELETE FROM change_log", "TRUNCATE change_log",
])
def test_even_the_database_owner_is_stopped(shop, admin, statement):
    with pytest.raises(psycopg.errors.RaiseException, match="cannot be edited"):
        admin.execute(statement)


def test_every_business_table_is_logged_or_never_edited(admin):
    """Fails when a later migration adds a table and forgets to protect its history."""
    unlogged = {"sessions", "change_log", "number_series"}
    missing = admin.execute(
        "SELECT c.relname FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid "
        "WHERE c.relkind IN ('r', 'p') AND a.attname = 'business_id' AND NOT EXISTS ("
        "  SELECT FROM pg_trigger t WHERE t.tgrelid = c.oid AND t.tgname IN ('log_change', 'keep_ledger'))"
    ).fetchall()
    assert {name for (name,) in missing} == unlogged


def test_backup_can_be_restored(shop, admin, tmp_path):
    shop.add("ravi")
    dump = backup.create(tmp_path)
    assert dump.stat().st_mode & 0o077 == 0
    shop.add("meena")  # After the backup, so it must not confuse the check.
    counts = backup.check(dump)
    assert counts["users"] >= 2 and counts["change_log"] >= 4
    left = admin.execute("SELECT count(*) FROM pg_database WHERE datname LIKE 'restore_check%'")
    assert left.fetchone()[0] == 0


def test_a_backup_with_missing_rows_is_caught(shop, tmp_path):
    dump = backup.create(tmp_path)
    manifest = dump.with_suffix(".json")
    counts = json.loads(manifest.read_text())
    counts["users"] += 1
    manifest.write_text(json.dumps(counts))
    with pytest.raises(RuntimeError, match="differ"):
        backup.check(dump)
