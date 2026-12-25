"""Back up the database, and prove that a backup can be restored.

python -m app.backup create backups/
python -m app.backup check backups/20261224-103000.dump
python -m app.backup copy backups/
python -m app.backup daily backups/
python -m app.backup healthy backups/
python -m app.backup decrypt backups/20261224-103000.dump > plain.dump

"daily" keeps running: it makes and checks a backup every night at 2:00 in India,
and keeps each one for 30 days. With the BACKUP_S3_ settings it also copies each one to
storage on another server, and tries again every 10 minutes until that works. "copy" does
only that, once. "healthy" fails when there is no backup, or no copy, from the last 26 hours.
The rest need ADMIN_DATABASE_URL, pg_dump and pg_restore. "check" restores into a
temporary database, compares every table's row count with the count taken at
backup time, and then drops the temporary database.

A backup holds every shop's customers, so it is encrypted when BACKUP_KEY is set (64 letters
and digits from "openssl rand -hex 32"). Several keys may stand there with a comma: the first
one encrypts, all of them can read. "daily" also forgets personal data that is no longer
needed (app/forget.py), after each good backup.
"""

import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import psycopg
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from psycopg import sql
from psycopg.conninfo import make_conninfo

from app import forget, products
from app.core import IST
from app.offsite import send, storage

KEEP = timedelta(days=30)
HOUR = 2
RECENT = timedelta(hours=26)
MAGIC = b"RWBACKUP1"
CHUNK = 1 << 20


def keys() -> list[AESGCM]:
    return [AESGCM(bytes.fromhex(key.strip())) for key in os.environ.get("BACKUP_KEY", "").split(",") if key.strip()]


def is_encrypted(dump: Path) -> bool:
    with dump.open("rb") as file:
        return file.read(len(MAGIC)) == MAGIC


def encrypt(source, target) -> None:
    """In chunks, so that a big backup needs little memory. Each chunk's place and whether it is
    the last one are sealed in too, so nobody can swap, repeat or cut chunks unnoticed."""
    cipher, start = keys()[0], os.urandom(4)
    target.write(MAGIC + start)
    number, chunk = 0, source.read(CHUNK)
    while True:
        after = source.read(CHUNK) if len(chunk) == CHUNK else b""
        last = not after
        sealed = cipher.encrypt(start + number.to_bytes(8), chunk, b"last" if last else b"more")
        target.write(len(sealed).to_bytes(4) + sealed)
        if last:
            return
        number, chunk = number + 1, after


def decrypt(source, target) -> None:
    ciphers = keys()
    if not ciphers:
        raise RuntimeError("This backup is encrypted. BACKUP_KEY is needed to read it.")
    assert source.read(len(MAGIC)) == MAGIC
    start, number, last = source.read(4), 0, False
    while not last:
        sealed = source.read(int.from_bytes(source.read(4)))
        for cipher in ciphers:
            for last in (False, True):
                try:
                    chunk = cipher.decrypt(start + number.to_bytes(8), sealed, b"last" if last else b"more")
                    break
                except InvalidTag:
                    continue
            else:
                continue
            ciphers = [cipher]
            break
        else:
            raise RuntimeError("This backup is damaged, or BACKUP_KEY is not the one that encrypted it")
        target.write(chunk)
        number += 1
    if source.read(1):
        raise RuntimeError("This backup is damaged: there is something after its end")


def feed(dump: Path, command: list[str]) -> None:
    """Run a command with the plain backup as its input. The plain text never touches the disk."""
    with dump.open("rb") as file:
        if not is_encrypted(dump):
            subprocess.run(command, stdin=file, check=True)
            return
        running = subprocess.Popen(command, stdin=subprocess.PIPE)
        try:
            decrypt(file, running.stdin)
            running.stdin.close()
        except BaseException:
            running.kill()
            running.wait()
            raise
        if running.wait():
            raise subprocess.CalledProcessError(running.returncode, command)


def row_counts(db) -> dict[str, int]:
    tables = db.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename"
    ).fetchall()
    return {
        table: db.execute(
            sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table))
        ).fetchone()[0]
        for (table,) in tables
    }


def create(folder: Path) -> Path:
    url = os.environ["ADMIN_DATABASE_URL"]
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{datetime.now(UTC):%Y%m%d-%H%M%S}.dump"
    partial = target.with_suffix(".partial")
    with psycopg.connect(url) as db:
        # The dump and the counts read the same snapshot, so sales made meanwhile
        # do not make them disagree.
        db.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        snapshot = db.execute("SELECT pg_export_snapshot()").fetchone()[0]
        partial.touch(mode=0o600)
        command = ["pg_dump", "--format=custom", f"--snapshot={snapshot}", url]
        with partial.open("wb") as file:
            if keys():
                with subprocess.Popen(command, stdout=subprocess.PIPE) as running:
                    encrypt(running.stdout, file)
                if running.returncode:
                    raise subprocess.CalledProcessError(running.returncode, "pg_dump")
            else:
                print("BACKUP_KEY is not set, so this backup is not encrypted", file=sys.stderr)
                subprocess.run(command, stdout=file, check=True)
        counts = row_counts(db)
    target.with_suffix(".json").write_text(json.dumps(counts, indent=2))
    partial.rename(target)  # A .dump file is therefore always complete.
    return target


def check(dump: Path) -> dict[str, int]:
    url = os.environ["ADMIN_DATABASE_URL"]
    expected = json.loads(dump.with_suffix(".json").read_text())
    name = f"restore_check_{uuid4().hex[:12]}"
    scratch = make_conninfo(url, dbname=name)
    with psycopg.connect(url, autocommit=True) as db:
        db.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(name)))
        try:
            feed(dump, ["pg_restore", "--exit-on-error", f"--dbname={scratch}"])
            with psycopg.connect(scratch) as restored:
                found = row_counts(restored)
        finally:
            db.execute(
                sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name))
            )
    if found != expected:
        raise RuntimeError(f"Restored rows differ: expected {expected}, found {found}")
    return found


def made_at(dump: Path) -> datetime:
    return datetime.strptime(dump.stem, "%Y%m%d-%H%M%S").replace(tzinfo=UTC)


def remove_old(folder: Path, now: datetime) -> None:
    """The newest backup always stays, even when new ones have been failing for weeks."""
    for dump in sorted(folder.glob("*.dump"))[:-1]:
        if made_at(dump) < now - KEEP:
            dump.unlink()
            dump.with_suffix(".json").unlink(missing_ok=True)
            dump.with_suffix(".copied").unlink(missing_ok=True)


def due(folder: Path, now: datetime) -> bool:
    """Whether the latest 2:00 has passed without a backup since."""
    night = now.astimezone(IST).replace(hour=HOUR, minute=0, second=0, microsecond=0)
    if night > now:
        night -= timedelta(days=1)
    dumps = sorted(folder.glob("*.dump"))
    return not dumps or made_at(dumps[-1]) < night


def nightly(folder: Path) -> None:
    dump = create(folder)
    try:
        rows = sum(check(dump).values())
    except Exception:
        dump.rename(dump.with_suffix(".bad"))  # So that it is tried again.
        raise
    print(f"Saved {dump}, restored it and matched {rows} rows")
    remove_old(folder, datetime.now(UTC))
    print("Learned", products.learn(os.environ["ADMIN_DATABASE_URL"]), "products")
    print("Forgot", forget.run(os.environ["ADMIN_DATABASE_URL"]) or "nothing: all of it is still needed")


def copy(folder: Path) -> int:
    """Copy the backups that are not on the other server yet, the newest first."""
    to = storage()
    waiting = [
        dump for dump in sorted(folder.glob("*.dump"), reverse=True)
        if not dump.with_suffix(".copied").exists()
    ] if to else []
    for dump in waiting:
        send(dump.with_suffix(".json"), to)
        send(dump, to)
        dump.with_suffix(".copied").touch()
        print(f"Copied {dump.name} to {to.bucket}")
    return len(waiting)


def healthy(folder: Path, now: datetime) -> bool:
    kind = "*.copied" if storage() else "*.dump"
    return any(made_at(file) > now - RECENT for file in folder.glob(kind))


def daily(folder: Path) -> None:
    while True:
        if due(folder, datetime.now(UTC)):
            try:
                nightly(folder)
            except Exception as error:  # noqa: BLE001 - tonight's problem must not end the backups.
                print(f"BACKUP FAILED: {error}", file=sys.stderr)
        try:
            copy(folder)
        except Exception as error:  # noqa: BLE001
            print(f"COPYING THE BACKUP FAILED: {error}", file=sys.stderr)
        time.sleep(600)


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("create", "check", "copy", "daily", "healthy", "decrypt"):
        sys.exit(__doc__)
    path = Path(sys.argv[2])
    if sys.argv[1] == "daily":
        daily(path)
    elif sys.argv[1] == "decrypt":
        if is_encrypted(path):
            with path.open("rb") as file:
                decrypt(file, sys.stdout.buffer)
        else:
            sys.stdout.buffer.write(path.read_bytes())
    elif sys.argv[1] == "create":
        print(f"Saved {create(path)}")
    elif sys.argv[1] == "copy":
        if not storage():
            sys.exit("Set BACKUP_S3_ENDPOINT and the other BACKUP_S3_ settings first")
        print(f"{copy(path)} copied")
    elif sys.argv[1] == "healthy":
        sys.exit(not healthy(path, datetime.now(UTC)))
    else:
        print(f"Restored and matched {sum(check(path).values())} rows")
