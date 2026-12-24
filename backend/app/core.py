"""What every route shares: who is asking, what they may do, and saving once."""

import hashlib
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Annotated
from uuid import UUID

from fastapi import Cookie, Depends, HTTPException, Request
from psycopg import Connection
from pydantic import BaseModel

from app.db import act_as, transaction
from app.permissions import ALL
from app.security import token_hash

IST = timezone(timedelta(hours=5, minutes=30))


@dataclass
class Caller:
    db: Connection
    user_id: UUID
    business_id: UUID
    is_owner: bool
    permissions: frozenset[str]

    def can(self, permission: str) -> bool:
        return permission in self.permissions


def signed_in(request: Request, session: Annotated[str | None, Cookie()] = None):
    if not session:
        raise HTTPException(401, "Please sign in")
    with transaction(request.app.state.pool) as db:
        found = db.execute("SELECT * FROM find_session(%s)", (token_hash(session),)).fetchone()
        if not found:
            raise HTTPException(401, "Please sign in")
        act_as(db, found["business_id"], found["user_id"])
        # Read on every request, so a changed role takes effect at once.
        role = db.execute(
            "SELECT r.is_owner, r.permissions FROM users u JOIN roles r ON r.id = u.role_id "
            "WHERE u.id = %s", (found["user_id"],)
        ).fetchone()
        yield Caller(
            db, found["user_id"], found["business_id"], role["is_owner"], held_by(role)
        )


def held_by(role: dict) -> frozenset[str]:
    return ALL if role["is_owner"] else ALL.intersection(role["permissions"])


# scope="function" commits before the reply is sent, so a failed save is never
# reported as a success.
SignedIn = Annotated[Caller, Depends(signed_in, scope="function")]


def needs(*permissions: str):
    """Allow a route only to people whose role has one of these permissions."""
    if not permissions or not ALL.issuperset(permissions):
        raise ValueError(f"{permissions} is not in app/permissions.py")

    def check(caller: SignedIn) -> Caller:
        if not caller.permissions.intersection(permissions):
            raise HTTPException(403, "Your role does not allow this")
        return caller

    check.permissions = frozenset(permissions)
    return Depends(check, scope="function")


def update(caller: Caller, table: str, row_id: UUID, body: BaseModel) -> None:
    """Save the fields that were sent. Column names come from the model, not the request."""
    values = body.model_dump(exclude_unset=True)
    if not values:
        return
    columns = ", ".join(f"{name} = %s" for name in values)
    done = caller.db.execute(
        f"UPDATE {table} SET {columns} WHERE id = %s", (*values.values(), row_id)
    )
    if not done.rowcount:
        raise HTTPException(404, "Not found")


def only_store(caller: Caller) -> UUID:
    """The first release has one store per business."""
    return caller.db.execute("SELECT id FROM stores ORDER BY created_at LIMIT 1").fetchone()["id"]


def fingerprint(body: BaseModel) -> bytes:
    """Tells a repeat of the same request from a different one with the same ID."""
    return hashlib.sha256(body.model_dump_json().encode()).digest()


def lock(caller: Caller, name: object, shared: bool = False) -> None:
    """Until this request ends, others that lock the same name wait. Shared locks do
    not wait for each other, only for a full one."""
    function = "pg_advisory_xact_lock_shared" if shared else "pg_advisory_xact_lock"
    caller.db.execute(
        f"SELECT {function}(hashtextextended(%s, 0))", (f"{caller.business_id}:{name}",)
    )


def financial_year(moment: datetime) -> str:
    """Indian financial year, April to March: 24 Dec 2026 gives '2627'."""
    local = moment.astimezone(IST)
    start = local.year if local.month >= 4 else local.year - 1
    return f"{start % 100:02d}{(start + 1) % 100:02d}"


def today() -> date:
    return datetime.now(IST).date()


def day_start(day: date) -> datetime:
    """Midnight in India, which is where a shop's day begins."""
    return datetime(day.year, day.month, day.day, tzinfo=IST)


def between(start: date, end: date) -> tuple[datetime, datetime]:
    """From the start of one day to the end of another."""
    if end < start or end - start > timedelta(days=400):
        raise HTTPException(422, "Choose a period of up to 400 days, with the start first")
    return day_start(start), day_start(end + timedelta(days=1))
