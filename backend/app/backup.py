"""Back up the database, and prove that a backup can be restored.

python -m app.backup create backups/
python -m app.backup check backups/20261224-103000.dump

Both need ADMIN_DATABASE_URL, pg_dump and pg_restore. "check" restores into a
temporary database, compares every table's row count with the count taken at
backup time, and then drops the temporary database.
"""

import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo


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
        subprocess.run(
            ["pg_dump", "--format=custom", f"--snapshot={snapshot}", f"--file={partial}", url],
            check=True,
        )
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
            subprocess.run(
                ["pg_restore", "--exit-on-error", f"--dbname={scratch}", str(dump)], check=True
            )
            with psycopg.connect(scratch) as restored:
                found = row_counts(restored)
        finally:
            db.execute(
                sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name))
            )
    if found != expected:
        raise RuntimeError(f"Restored rows differ: expected {expected}, found {found}")
    return found


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("create", "check"):
        sys.exit(__doc__)
    path = Path(sys.argv[2])
    if sys.argv[1] == "create":
        print(f"Saved {create(path)}")
    else:
        print(f"Restored and matched {sum(check(path).values())} rows")
