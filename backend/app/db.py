"""Connections for the web server, and the guard that keeps businesses apart."""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool


def open_pool(variable: str = "DATABASE_URL", group: str = "retailerswish_app") -> ConnectionPool:
    pool = ConnectionPool(
        os.environ[variable], min_size=1, max_size=10, open=False,
        kwargs={"row_factory": dict_row},
    )
    pool.open(wait=True)
    try:
        refuse_powerful_role(pool, variable, group)
    except BaseException:
        pool.close()
        raise
    return pool


def refuse_powerful_role(pool: ConnectionPool, variable: str, group: str) -> None:
    """Row level security is silently skipped for superusers and table owners."""
    with pool.connection() as db:
        row = db.execute(
            "SELECT bool_or(r.rolsuper OR r.rolbypassrls OR EXISTS ("
            "    SELECT FROM pg_tables t WHERE t.schemaname = 'public' AND t.tableowner = r.rolname"
            ") OR (r.rolname IN ('retailerswish_app', 'retailerswish_panel') AND r.rolname <> %s)"
            ") AS powerful FROM pg_roles r WHERE pg_has_role(current_user, r.oid, 'MEMBER')", (group,)
        ).fetchone()
    if row["powerful"]:
        raise RuntimeError(
            f"{variable} uses a role that can see every business. "
            f"Use a login that is only a member of {group}."
        )


def act_as(db: Connection, business_id: UUID, user_id: UUID) -> None:
    """Limit this transaction to one business and name the user for the change log."""
    db.execute(
        "SELECT set_config('app.business_id', %s, true), set_config('app.user_id', %s, true)",
        (str(business_id), str(user_id)),
    )


def limit_to_store(db: Connection, store_id: UUID | None) -> None:
    """Show and accept only this store's stock, documents and money. None means every store."""
    db.execute("SELECT set_config('app.store_id', %s, true)", (str(store_id or ""),))


@contextmanager
def transaction(pool: ConnectionPool) -> Iterator[Connection]:
    with pool.connection() as db:
        yield db
