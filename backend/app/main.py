"""RetailersWish web server."""

import os
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Cookie, Depends, FastAPI, HTTPException, Query, Request, Response
from psycopg import Connection
from psycopg.errors import ForeignKeyViolation, UniqueViolation
from pydantic import AfterValidator, BaseModel

from app.db import act_as, open_pool, transaction
from app.fields import Address, Gstin, Name, Password, ShopCode, Username
from app.permissions import ALL, CATALOGUE, HISTORY_NEEDS, complete
from app.security import hash_password, new_token, password_matches, token_hash

SESSION_DAYS = 30
MAX_FAILURES = 10  # wrong passwords for one login within 15 minutes


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.pool = open_pool()
    yield
    app.state.pool.close()


app = FastAPI(title="RetailersWish", lifespan=lifespan)


# ---- Who is asking ----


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


def needs(permission: str):
    """Allow a route only to people whose role has this permission."""
    if permission not in ALL:
        raise ValueError(f"{permission} is not in app/permissions.py")

    def check(caller: SignedIn) -> Caller:
        if not caller.can(permission):
            raise HTTPException(403, "Your role does not allow this")
        return caller

    check.permission = permission
    return Depends(check, scope="function")


# ---- Signing in and out ----


class Login(BaseModel):
    shop_code: ShopCode
    username: Username
    password: str


@app.post("/api/login", status_code=204)
def login(body: Login, request: Request, response: Response):
    who = (body.shop_code, body.username)
    pool = request.app.state.pool
    with transaction(pool) as db:
        db.execute("DELETE FROM login_failures WHERE at < now() - interval '15 minutes'")
        failures = db.execute(
            "SELECT count(*) AS n FROM login_failures WHERE code = %s AND username = %s", who
        ).fetchone()["n"]
        found = db.execute("SELECT * FROM find_login(%s, %s)", who).fetchone()
    if failures >= MAX_FAILURES:
        raise HTTPException(429, "Too many wrong passwords. Try again in 15 minutes.")

    if not password_matches(found and found["password_hash"], body.password):
        with transaction(pool) as db:
            db.execute("INSERT INTO login_failures (code, username) VALUES (%s, %s)", who)
        raise HTTPException(401, "The shop code, username or password is wrong")

    token = new_token()
    with transaction(pool) as db:
        act_as(db, found["business_id"], found["user_id"])
        db.execute("DELETE FROM login_failures WHERE code = %s AND username = %s", who)
        db.execute("DELETE FROM sessions WHERE expires_at < now()")
        db.execute(
            "INSERT INTO sessions (token_hash, business_id, user_id, expires_at) "
            "VALUES (%s, %s, %s, now() + make_interval(days => %s))",
            (token_hash(token), found["business_id"], found["user_id"], SESSION_DAYS),
        )
    response.set_cookie(
        "session", token, max_age=SESSION_DAYS * 86400, httponly=True, samesite="strict",
        secure=os.environ.get("INSECURE_COOKIES") != "1",
    )


@app.post("/api/logout", status_code=204)
def logout(caller: SignedIn, response: Response, session: Annotated[str, Cookie()]):
    caller.db.execute("DELETE FROM sessions WHERE token_hash = %s", (token_hash(session),))
    response.delete_cookie("session")


def end_sessions(caller: Caller, user_id: UUID, keep: str | None = None) -> None:
    caller.db.execute(
        "DELETE FROM sessions WHERE user_id = %s AND token_hash IS DISTINCT FROM %s",
        (user_id, token_hash(keep) if keep else None),
    )


# ---- The signed-in user ----


@app.get("/api/me")
def me(caller: SignedIn):
    """The permissions tell the screens which features and tabs to show."""
    user = caller.db.execute(
        "SELECT u.id, u.username, u.name, r.name AS role, b.name AS business, "
        "       b.code AS shop_code "
        "FROM users u JOIN businesses b ON b.id = u.business_id JOIN roles r ON r.id = u.role_id "
        "WHERE u.id = %s",
        (caller.user_id,),
    ).fetchone()
    return {**user, "permissions": sorted(caller.permissions)}


class OwnPassword(BaseModel):
    current: str
    new: Password


@app.post("/api/me/password", status_code=204)
def change_own_password(body: OwnPassword, caller: SignedIn, session: Annotated[str, Cookie()]):
    stored = caller.db.execute(
        "SELECT password_hash FROM users WHERE id = %s", (caller.user_id,)
    ).fetchone()["password_hash"]
    if not password_matches(stored, body.current):
        raise HTTPException(400, "Your current password is wrong")
    set_password(caller, caller.user_id, body.new)
    end_sessions(caller, caller.user_id, keep=session)


# ---- Business and stores ----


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


# In the Edit models a field may be left out, but only gstin may be sent as null.
class BusinessEdit(BaseModel):
    name: Name = None
    gstin: Gstin | None = None


@app.get("/api/business")
def business(caller: Annotated[Caller, needs("business.details.view")]):
    return caller.db.execute("SELECT id, code, name, gstin FROM businesses").fetchone()


@app.patch("/api/business", status_code=204)
def edit_business(body: BusinessEdit, caller: Annotated[Caller, needs("business.details.edit")]):
    update(caller, "businesses", caller.business_id, body)


class StoreEdit(BaseModel):
    name: Name = None
    address: Address = None


@app.get("/api/stores")
def stores(caller: Annotated[Caller, needs("stores.list.view")]):
    return caller.db.execute("SELECT id, name, address FROM stores ORDER BY name").fetchall()


@app.patch("/api/stores/{store_id}", status_code=204)
def edit_store(
    store_id: UUID, body: StoreEdit, caller: Annotated[Caller, needs("stores.list.edit")]
):
    try:
        update(caller, "stores", store_id, body)
    except UniqueViolation:
        raise HTTPException(409, "Another store has this name") from None


# ---- Roles ----


def known(permissions: list[str]) -> list[str]:
    unknown = set(permissions) - ALL
    if unknown:
        raise ValueError(f"unknown permissions: {', '.join(sorted(unknown))}")
    return permissions


Permissions = Annotated[list[str], AfterValidator(known), AfterValidator(complete)]


class NewRole(BaseModel):
    name: Name
    permissions: Permissions


class RoleEdit(BaseModel):
    name: Name = None
    permissions: Permissions = None


def lock_staff(caller: Caller) -> None:
    """One staff or role change at a time, so each check below sees the latest state."""
    caller.db.execute("SELECT FROM businesses FOR UPDATE")


def refuse_more_access(caller: Caller, role: dict) -> None:
    """Nobody may give, change or take over access that they do not have themselves."""
    if (role["is_owner"] and not caller.is_owner) or not held_by(role) <= caller.permissions:
        raise HTTPException(403, "This role has more access than yours")


def find_role(caller: Caller, role_id: UUID) -> dict:
    role = caller.db.execute(
        "SELECT is_owner, permissions FROM roles WHERE id = %s", (role_id,)
    ).fetchone()
    if not role:
        raise HTTPException(404, "No such role")
    return role


@app.get("/api/permissions")
def permission_list(caller: Annotated[Caller, needs("staff.roles.view")]):
    """Every feature, tab and action, for the screen that edits a role."""
    return CATALOGUE


@app.get("/api/roles")
def roles(caller: Annotated[Caller, needs("staff.roles.view")]):
    rows = caller.db.execute(
        "SELECT r.id, r.name, r.is_owner, r.permissions, "
        "       (SELECT count(*) FROM users u WHERE u.role_id = r.id AND u.active) AS people "
        "FROM roles r ORDER BY r.is_owner DESC, r.name"
    ).fetchall()
    return [{**row, "permissions": sorted(held_by(row))} for row in rows]


@app.post("/api/roles", status_code=201)
def add_role(body: NewRole, caller: Annotated[Caller, needs("staff.roles.edit")]):
    lock_staff(caller)
    refuse_more_access(caller, {"is_owner": False, "permissions": body.permissions})
    try:
        return caller.db.execute(
            "INSERT INTO roles (business_id, name, permissions) VALUES (%s, %s, %s) RETURNING id",
            (caller.business_id, body.name, body.permissions),
        ).fetchone()
    except UniqueViolation:
        raise HTTPException(409, "Another role has this name") from None


@app.patch("/api/roles/{role_id}", status_code=204)
def edit_role(
    role_id: UUID, body: RoleEdit, caller: Annotated[Caller, needs("staff.roles.edit")]
):
    lock_staff(caller)
    role = find_role(caller, role_id)
    if role["is_owner"]:
        raise HTTPException(409, "The owner role always has full access and cannot be changed")
    refuse_more_access(caller, role)
    if body.permissions is not None:
        refuse_more_access(caller, {"is_owner": False, "permissions": body.permissions})
    try:
        update(caller, "roles", role_id, body)
    except UniqueViolation:
        raise HTTPException(409, "Another role has this name") from None


@app.delete("/api/roles/{role_id}", status_code=204)
def delete_role(role_id: UUID, caller: Annotated[Caller, needs("staff.roles.edit")]):
    lock_staff(caller)
    role = find_role(caller, role_id)
    if role["is_owner"]:
        raise HTTPException(409, "The owner role cannot be deleted")
    refuse_more_access(caller, role)
    try:
        caller.db.execute("DELETE FROM roles WHERE id = %s", (role_id,))
    except ForeignKeyViolation:
        raise HTTPException(409, "Move everyone to another role first") from None


# ---- Staff ----


class NewUser(BaseModel):
    username: Username
    name: Name
    role_id: UUID
    password: Password


class UserEdit(BaseModel):
    name: Name = None
    role_id: UUID = None
    active: bool = None


class NewPassword(BaseModel):
    password: Password


EditPeople = Annotated[Caller, needs("staff.people.edit")]


def refuse_senior_user(caller: Caller, user_id: UUID) -> None:
    role = caller.db.execute(
        "SELECT r.is_owner, r.permissions FROM users u JOIN roles r ON r.id = u.role_id "
        "WHERE u.id = %s", (user_id,)
    ).fetchone()
    if not role:
        raise HTTPException(404, "Not found")
    refuse_more_access(caller, role)


@app.get("/api/users")
def users(caller: Annotated[Caller, needs("staff.people.view")]):
    return caller.db.execute(
        "SELECT u.id, u.username, u.name, u.role_id, r.name AS role, u.active "
        "FROM users u JOIN roles r ON r.id = u.role_id ORDER BY u.active DESC, u.name"
    ).fetchall()


@app.post("/api/users", status_code=201)
def add_user(body: NewUser, caller: EditPeople):
    lock_staff(caller)
    refuse_more_access(caller, find_role(caller, body.role_id))
    try:
        return caller.db.execute(
            "INSERT INTO users (business_id, username, name, role_id, password_hash) "
            "VALUES (%s, %s, %s, %s, %s) RETURNING id",
            (caller.business_id, body.username, body.name, body.role_id,
             hash_password(body.password)),
        ).fetchone()
    except UniqueViolation:
        raise HTTPException(409, "This username is already taken") from None


@app.patch("/api/users/{user_id}", status_code=204)
def edit_user(user_id: UUID, body: UserEdit, caller: EditPeople):
    lock_staff(caller)
    refuse_senior_user(caller, user_id)
    if body.role_id:
        refuse_more_access(caller, find_role(caller, body.role_id))
    update(caller, "users", user_id, body)
    owners = caller.db.execute(
        "SELECT count(*) AS n FROM users u JOIN roles r ON r.id = u.role_id "
        "WHERE r.is_owner AND u.active"
    ).fetchone()["n"]
    if not owners:
        raise HTTPException(409, "The business needs at least one active owner")
    if body.active is False:
        end_sessions(caller, user_id)


@app.post("/api/users/{user_id}/password", status_code=204)
def reset_password(user_id: UUID, body: NewPassword, caller: EditPeople):
    lock_staff(caller)
    refuse_senior_user(caller, user_id)
    set_password(caller, user_id, body.password)
    end_sessions(caller, user_id)


def set_password(caller: Caller, user_id: UUID, password: str) -> None:
    done = caller.db.execute(
        "UPDATE users SET password_hash = %s WHERE id = %s", (hash_password(password), user_id)
    )
    if not done.rowcount:
        raise HTTPException(404, "Not found")


# ---- Change history ----


@app.get("/api/changes")
def changes(
    caller: Annotated[Caller, needs("history.changes.view")],
    before_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
):
    """Newest first. For the next page, send the last id you received as before_id."""
    return caller.db.execute(
        "SELECT c.id, c.at, coalesce(u.name, 'RetailersWish support') AS by, c.action, "
        "       c.table_name, c.row_id, c.before, c.after "
        "FROM change_log c LEFT JOIN users u ON u.id = c.user_id "
        "WHERE (%(before)s::bigint IS NULL OR c.id < %(before)s) AND c.table_name = ANY(%(tables)s) "
        "ORDER BY c.id DESC LIMIT %(limit)s",
        {
            "before": before_id,
            "limit": limit,
            "tables": [table for table, view in HISTORY_NEEDS.items() if caller.can(view)],
        },
    ).fetchall()


@app.get("/api/health")
def health(request: Request):
    with transaction(request.app.state.pool) as db:
        db.execute("SELECT 1")
    return {"ok": True}
