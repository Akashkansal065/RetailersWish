import io
import json
import os
import time
from datetime import UTC, datetime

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
    # Sign-ins, errors and questions only say what happened. They are never part of the shop's own data.
    # Stock totals are the sum of movements that are never edited.
    # A photo is only a picture, and Razorpay says what became of a payment that was asked for.
    # A session with the GST portal ends within hours, and holds only sealed keys.
    unlogged = {"account_months", "alerts", "push_devices", "low_told", "returns_sent", "item_photos", "payment_requests", "portal_sessions", "sessions", "change_log", "number_series", "stock_totals", "sign_ins", "error_log", "tickets",
                "supplier_items", "supplier_links", "two_steps"}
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
    # Another test may be checking a backup of its own at this moment.
    until = time.monotonic() + 30
    while admin.execute("SELECT 1 FROM pg_database WHERE datname LIKE 'restore_check%'").fetchone():
        assert time.monotonic() < until, "The copy made for the check was not removed"
        time.sleep(0.2)


def test_a_backup_with_missing_rows_is_caught(shop, tmp_path):
    dump = backup.create(tmp_path)
    manifest = dump.with_suffix(".json")
    counts = json.loads(manifest.read_text())
    counts["users"] += 1
    manifest.write_text(json.dumps(counts))
    with pytest.raises(RuntimeError, match="differ"):
        backup.check(dump)


def test_an_encrypted_backup(shop, tmp_path, monkeypatch):
    shop.item("Rare Secret Soap")
    old, new = "ab" * 32, "cd" * 32
    monkeypatch.setenv("BACKUP_KEY", old)
    dump = backup.create(tmp_path)
    assert backup.is_encrypted(dump) and b"PGDMP" not in dump.read_bytes()
    assert backup.check(dump)["items"] >= 1
    monkeypatch.setenv("BACKUP_KEY", f"{new},{old}")
    assert backup.check(dump)["items"] >= 1
    monkeypatch.setenv("BACKUP_KEY", new)
    with pytest.raises(RuntimeError, match="not the one"):
        backup.check(dump)
    monkeypatch.delenv("BACKUP_KEY")
    with pytest.raises(RuntimeError, match="BACKUP_KEY is needed"):
        backup.check(dump)


@pytest.mark.parametrize("size", [0, 1, 50, 64, 128, 200])
def test_encryption_notices_every_change(size, monkeypatch):
    monkeypatch.setenv("BACKUP_KEY", "ab" * 32)
    monkeypatch.setattr(backup, "CHUNK", 64)

    def read(data):
        plain = io.BytesIO()
        backup.decrypt(io.BytesIO(data), plain)
        return plain.getvalue()

    text, sealed = os.urandom(size), io.BytesIO()
    backup.encrypt(io.BytesIO(text), sealed)
    sealed = sealed.getvalue()
    assert read(sealed) == text
    head, chunk = len(backup.MAGIC) + 4, 4 + 64 + 16
    broken = [sealed[:-1], sealed + b"x", sealed[:-1] + bytes([sealed[-1] ^ 1])]
    if size > 64:  # The last chunk is missing, or two chunks changed places.
        broken.append(sealed[:head + chunk])
        broken.append(sealed[:head] + sealed[head + chunk:] + sealed[head:head + chunk])
    for data in broken:
        with pytest.raises(RuntimeError, match="damaged"):
            read(data)


def test_nightly_backup_is_due_once_a_day(tmp_path):
    def at(text):
        return datetime.fromisoformat(f"{text}+05:30")

    assert backup.due(tmp_path, at("2026-12-24T10:00"))
    (tmp_path / "20261223-204000.dump").touch()  # 2:10 on the 24th in India
    assert not backup.due(tmp_path, at("2026-12-24T10:00"))
    assert not backup.due(tmp_path, at("2026-12-25T01:59"))
    assert backup.due(tmp_path, at("2026-12-25T02:00"))


def test_old_backups_go_but_the_newest_stays(tmp_path):
    for name in ("20261001-000000", "20261002-000000", "20261120-000000"):
        (tmp_path / f"{name}.dump").touch()
        (tmp_path / f"{name}.json").touch()
    backup.remove_old(tmp_path, datetime(2026, 11, 25, tzinfo=UTC))
    assert [file.name for file in sorted(tmp_path.iterdir())] == ["20261120-000000.dump", "20261120-000000.json"]
    backup.remove_old(tmp_path, datetime(2027, 11, 25, tzinfo=UTC))
    assert len(list(tmp_path.glob("*.dump"))) == 1
