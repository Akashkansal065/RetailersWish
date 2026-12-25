"""What every route shares: who is asking, what they may do, and saving once."""

import hashlib
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Annotated
from uuid import UUID

from fastapi import Cookie, Depends, Header, HTTPException, Request
from psycopg import Connection
from pydantic import BaseModel

from app import access
from app.db import act_as, limit_to_store, transaction
from app.permissions import ALL, KEPT_AFTER_END, WHOLE_BUSINESS, without_tabs
from app.security import token_hash

IST = timezone(timedelta(hours=5, minutes=30))


@dataclass
class Caller:
    db: Connection
    user_id: UUID
    business_id: UUID
    is_owner: bool
    permissions: frozenset[str]  # what the role allows, the plan includes, and the end leaves
    role_permissions: frozenset[str]  # what the role allows, whatever the plan is
    plan_permissions: frozenset[str]  # what would be allowed if the subscription had not ended
    closed_from: datetime | None  # when the subscription and its days of grace were over
    home: UUID | None  # the only store this person may work in, or None for every store
    store: UUID | None  # the store this request is about, or None for every store

    def can(self, permission: str) -> bool:
        return permission in self.permissions


def signed_in(
    request: Request,
    session: Annotated[str | None, Cookie()] = None,
    x_store: Annotated[UUID | None, Header()] = None,
):
    if not session:
        raise HTTPException(401, "Please sign in")
    with transaction(request.app.state.pool) as db:
        found = db.execute("SELECT * FROM find_session(%s)", (token_hash(session),)).fetchone()
        if not found:
            raise HTTPException(401, "Please sign in")
        act_as(db, found["business_id"], found["user_id"])
        request.state.who = (found["business_id"], found["user_id"])  # for the list of problems
        db.execute(
            # A request that runs at the same time already says that they are here.
            "UPDATE sessions SET last_seen = now() WHERE token_hash = ("
            "  SELECT token_hash FROM sessions WHERE token_hash = %s "
            "  AND last_seen < now() - interval '5 minutes' FOR UPDATE SKIP LOCKED)",
            (token_hash(session),),
        )
        # Read on every request, so a changed role takes effect at once.
        role = db.execute(
            "SELECT r.is_owner, r.permissions, u.store_id, x.left_out, "
            "  CASE WHEN subscription_over(s.ends_on) THEN s.ends_on + g.grace_days END AS last_day "
            "FROM users u JOIN roles r ON r.id = u.role_id "
            "JOIN subscriptions s ON s.business_id = u.business_id JOIN subscription_rights x ON x.business_id = s.business_id "
            "CROSS JOIN service_settings g WHERE u.id = %s", (found["user_id"],)
        ).fetchone()
        home = role["store_id"]
        if x_store and home and x_store != home:
            raise HTTPException(403, "Your account is for another store. Reload the page.")
        if x_store and not db.execute("SELECT 1 FROM stores WHERE id = %s", (x_store,)).fetchone():
            raise HTTPException(404, "No such store")
        store = x_store or home
        limit_to_store(db, store)
        by_role = held_by(role) - (WHOLE_BUSINESS if home else frozenset())
        by_plan = without_tabs(by_role, role["left_out"])
        ended = role["last_day"]
        now = by_plan if not ended else frozenset(
            one for one in by_plan if one.endswith(".view") or one in KEPT_AFTER_END)
        yield Caller(
            db, found["user_id"], found["business_id"], role["is_owner"], now, by_role, by_plan,
            day_start(ended + timedelta(days=1)) if ended else None, home, store,
        )
        access.opened(
            request, db, found["business_id"], found["user_id"], request.client.host if request.client else "")


def held_by(role: dict) -> frozenset[str]:
    return ALL if role["is_owner"] else ALL.intersection(role["permissions"])


# scope="function" commits before the reply is sent, so a failed save is never
# reported as a success.
SignedIn = Annotated[Caller, Depends(signed_in, scope="function")]


def needs(*permissions: str, after_end: bool = False):
    """Allow a route only to people whose role has one of these permissions. With after_end
    it stays open when the subscription has ended, and the route decides what to accept."""
    if not permissions or not ALL.issuperset(permissions):
        raise ValueError(f"{permissions} is not in app/permissions.py")

    def check(caller: SignedIn) -> Caller:
        if not caller.permissions.intersection(permissions):
            if caller.plan_permissions.intersection(permissions):
                if after_end:
                    return caller
                raise HTTPException(402, "The subscription has ended, so you can look but not change anything")
            if caller.role_permissions.intersection(permissions):
                raise HTTPException(402, "Your plan does not include this")
            raise HTTPException(403, "Your role does not allow this")
        return caller

    check.permissions = frozenset(permissions)
    return Depends(check, scope="function")


def update(
    caller: Caller, table: str, row_id: UUID, body: BaseModel, but: tuple[str, ...] = (),
) -> None:
    """Save the fields that were sent. Column names come from the model, not the request."""
    values = body.model_dump(exclude_unset=True, exclude=set(but))
    if not values:
        return
    columns = ", ".join(f"{name} = %s" for name in values)
    done = caller.db.execute(
        f"UPDATE {table} SET {columns} WHERE id = %s", (*values.values(), row_id)
    )
    if not done.rowcount:
        raise HTTPException(404, "Not found")


def locked_until(caller: Caller) -> date | None:
    """The last day of the months that the owner or accountant has locked."""
    return caller.db.execute("SELECT locked_until FROM businesses").fetchone()["locked_until"]


def refuse_locked(caller: Caller, day: date) -> None:
    last = locked_until(caller)
    if last and day <= last:
        raise HTTPException(409, f"The books are locked up to {last:%d-%m-%Y}. Choose a later date, or "
                                 "ask the owner to open that month.")


def one_store(caller: Caller) -> UUID:
    """The store that a change belongs to. A business with one store never has to say."""
    if caller.store:
        return caller.store
    stores = caller.db.execute("SELECT id FROM stores LIMIT 2").fetchall()
    if len(stores) > 1:
        raise HTTPException(422, "Choose one store at the top of the menu first")
    return stores[0]["id"]


@contextmanager
def every_store(caller: Caller) -> Iterator[None]:
    """For checks that must see the whole business, such as whether an ID was used before.

    After an error the request ends, so the limit is only put back on success.
    """
    before, caller.store = caller.store, None
    limit_to_store(caller.db, None)
    yield
    caller.store = before
    limit_to_store(caller.db, before)


@contextmanager
def in_store(caller: Caller, store: UUID) -> Iterator[None]:
    """Makes a change for this store, when one action touches several."""
    before, caller.store = caller.store, store
    limit_to_store(caller.db, store)
    yield
    caller.store = before
    limit_to_store(caller.db, before)


def fingerprint(body: BaseModel) -> bytes:
    """Tells a repeat of the same request from a different one with the same ID.

    Leaves out defaults, so adding an optional field later does not make a bill that
    is still waiting on a counter look different.
    """
    return hashlib.sha256(body.model_dump_json(exclude_defaults=True).encode()).digest()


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
