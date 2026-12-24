"""RetailersWish web server."""

import os
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Cookie, Depends, FastAPI, HTTPException, Query, Request, Response
from psycopg import Connection
from psycopg.errors import UniqueViolation
from pydantic import BaseModel

from app.db import act_as, open_pool, transaction
from app.fields import Address, Gstin, Name, Password, ShopCode, Username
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
    role: str


def signed_in(request: Request, session: Annotated[str | None, Cookie()] = None):
    if not session:
        raise HTTPException(401, "Please sign in")
    with transaction(request.app.state.pool) as db:
        found = db.execute("SELECT * FROM find_session(%s)", (token_hash(session),)).fetchone()
        if not found:
            raise HTTPException(401, "Please sign in")
        act_as(db, found["business_id"], found["user_id"])
        user = db.execute("SELECT role FROM users WHERE id = %s", (found["user_id"],)).fetchone()
        yield Caller(db, found["user_id"], found["business_id"], user["role"])


# scope="function" commits before the reply is sent, so a failed save is never
# reported as a success.
SignedIn = Annotated[Caller, Depends(signed_in, scope="function")]


def owner_only(caller: SignedIn) -> Caller:
    if caller.role != "owner":
        raise HTTPException(403, "Only an owner can do this")
    return caller


Owner = Annotated[Caller, Depends(owner_only, scope="function")]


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
    return caller.db.execute(
        "SELECT u.id, u.username, u.name, u.role, b.name AS business, b.code AS shop_code "
        "FROM users u JOIN businesses b ON b.id = u.business_id WHERE u.id = %s",
        (caller.user_id,),
    ).fetchone()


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
def business(caller: SignedIn):
    return caller.db.execute("SELECT id, code, name, gstin FROM businesses").fetchone()


@app.patch("/api/business", status_code=204)
def edit_business(body: BusinessEdit, caller: Owner):
    update(caller, "businesses", caller.business_id, body)


class StoreEdit(BaseModel):
    name: Name = None
    address: Address = None


@app.get("/api/stores")
def stores(caller: SignedIn):
    return caller.db.execute("SELECT id, name, address FROM stores ORDER BY name").fetchall()


@app.patch("/api/stores/{store_id}", status_code=204)
def edit_store(store_id: UUID, body: StoreEdit, caller: Owner):
    try:
        update(caller, "stores", store_id, body)
    except UniqueViolation:
        raise HTTPException(409, "Another store has this name") from None


# ---- Staff ----

Role = Literal["owner", "cashier"]


class NewUser(BaseModel):
    username: Username
    name: Name
    role: Role
    password: Password


class UserEdit(BaseModel):
    name: Name = None
    role: Role = None
    active: bool = None


class NewPassword(BaseModel):
    password: Password


@app.get("/api/users")
def users(caller: Owner):
    return caller.db.execute(
        "SELECT id, username, name, role, active FROM users ORDER BY active DESC, name"
    ).fetchall()


@app.post("/api/users", status_code=201)
def add_user(body: NewUser, caller: Owner):
    try:
        return caller.db.execute(
            "INSERT INTO users (business_id, username, name, role, password_hash) "
            "VALUES (%s, %s, %s, %s, %s) RETURNING id",
            (caller.business_id, body.username, body.name, body.role, hash_password(body.password)),
        ).fetchone()
    except UniqueViolation:
        raise HTTPException(409, "This username is already taken") from None


@app.patch("/api/users/{user_id}", status_code=204)
def edit_user(user_id: UUID, body: UserEdit, caller: Owner):
    # Lock the business so two owners cannot remove each other at the same moment.
    caller.db.execute("SELECT FROM businesses FOR UPDATE")
    update(caller, "users", user_id, body)
    owners = caller.db.execute(
        "SELECT count(*) AS n FROM users WHERE role = 'owner' AND active"
    ).fetchone()["n"]
    if not owners:
        raise HTTPException(409, "The business needs at least one active owner")
    if body.active is False:
        end_sessions(caller, user_id)


@app.post("/api/users/{user_id}/password", status_code=204)
def reset_password(user_id: UUID, body: NewPassword, caller: Owner):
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
    caller: Owner,
    before_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
):
    """Newest first. For the next page, send the last id you received as before_id."""
    return caller.db.execute(
        "SELECT c.id, c.at, coalesce(u.name, 'RetailersWish support') AS by, c.action, "
        "       c.table_name, c.row_id, c.before, c.after "
        "FROM change_log c LEFT JOIN users u ON u.id = c.user_id "
        "WHERE %(before)s::bigint IS NULL OR c.id < %(before)s "
        "ORDER BY c.id DESC LIMIT %(limit)s",
        {"before": before_id, "limit": limit},
    ).fetchall()


@app.get("/api/health")
def health(request: Request):
    with transaction(request.app.state.pool) as db:
        db.execute("SELECT 1")
    return {"ok": True}
