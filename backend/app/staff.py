"""Business details, stores, roles, staff and the change history."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from psycopg.errors import CheckViolation, ForeignKeyViolation, UniqueViolation
from pydantic import AfterValidator, BaseModel, Field, StringConstraints

from app.core import Caller, held_by, needs, update
from app.fields import (
    Address,
    City,
    Gstin,
    Licence,
    Name,
    Note,
    Password,
    Phone,
    Pincode,
    StateCode,
    Username,
)
from app.permissions import ALL, CATALOGUE, FIELD_SALESPERSON, HISTORY_NEEDS, complete
from app.security import hash_password, token_hash

router = APIRouter()


def end_sessions(caller: Caller, user_id: UUID, keep: str | None = None) -> None:
    caller.db.execute(
        "DELETE FROM sessions WHERE user_id = %s AND token_hash IS DISTINCT FROM %s",
        (user_id, token_hash(keep) if keep else None),
    )


# ---- Business and stores ----


UpiId = Annotated[str, StringConstraints(
    strip_whitespace=True, pattern=r"^([A-Za-z0-9._-]{2,100}@[A-Za-z][A-Za-z0-9]{1,60})?$",
)]


# In the Edit models a field may be left out, but only gstin may be sent as null.
class BusinessEdit(BaseModel):
    name: Name = None
    gst_scheme: Literal["regular", "composition", "unregistered"] = None
    gstin: Gstin | None = None
    state_code: StateCode = None
    phone: Phone = None
    bill_footer: Note = None
    discount_limit: Annotated[int, Field(ge=0, le=100)] = None
    credit_days: Annotated[int, Field(ge=0, le=3650)] = None
    point_spend: Annotated[int, Field(ge=0, le=10_000_000)] = None
    point_value: Annotated[int, Field(gt=0, le=1_000_000)] = None
    upi_id: UpiId = None
    online: Literal["off", "chosen", "all"] = None
    online_note: Note = None
    medical: bool = None
    distributor: bool = None
    rx_ask: Literal["all", "H1"] = None


@router.get("/api/business")
def business(caller: Annotated[Caller, needs("business.details.view")]):
    return caller.db.execute(
        "SELECT id, code, name, gst_scheme, gstin, state_code, phone, bill_footer, discount_limit, "
        "       credit_days, point_spend, point_value, upi_id, online, online_note, "
        "       medical, distributor, rx_ask "
        "FROM businesses"
    ).fetchone()


@router.patch("/api/business", status_code=204)
def edit_business(body: BusinessEdit, caller: Annotated[Caller, needs("business.details.edit")]):
    if body.gstin:
        body.state_code = body.gstin[:2]
    before = caller.db.execute("SELECT distributor FROM businesses").fetchone()
    try:
        update(caller, "businesses", caller.business_id, body)
    except CheckViolation:
        raise HTTPException(
            422, "A GST scheme needs a GSTIN, and the state must match its first two digits"
        ) from None
    if body.distributor and not before["distributor"]:
        # Ready to give to the people who take orders outside. The shop may change it.
        caller.db.execute(
            "INSERT INTO roles (business_id, name, permissions) VALUES (%s, 'Field salesperson', %s) "
            "ON CONFLICT DO NOTHING", (caller.business_id, sorted(FIELD_SALESPERSON)),
        )


class NewStore(BaseModel):
    name: Name
    address: Address = ""
    city: City = ""
    pincode: Pincode = ""
    drug_licence: Licence = ""
    pharmacist: Licence = ""
    fssai: Licence = ""


class StoreEdit(BaseModel):
    name: Name = None
    address: Address = None
    city: City = None
    pincode: Pincode = None
    drug_licence: Licence = None
    pharmacist: Licence = None
    fssai: Licence = None


@router.get("/api/stores")
def stores(caller: Annotated[Caller, needs("stores.list.view")]):
    return caller.db.execute(
        "SELECT id, name, address, city, pincode, drug_licence, pharmacist, fssai FROM stores ORDER BY name"
    ).fetchall()


@router.post("/api/stores", status_code=201)
def add_store(body: NewStore, caller: Annotated[Caller, needs("stores.list.edit")]):
    try:
        values = body.model_dump() | {"business_id": caller.business_id}
        return caller.db.execute(
            f"INSERT INTO stores ({', '.join(values)}) "
            f"VALUES ({', '.join(['%s'] * len(values))}) RETURNING id", list(values.values()),
        ).fetchone()
    except UniqueViolation:
        raise HTTPException(409, "Another store has this name") from None


@router.patch("/api/stores/{store_id}", status_code=204)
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


@router.get("/api/permissions")
def permission_list(caller: Annotated[Caller, needs("staff.roles.view")]):
    """Every feature, tab and action, for the screen that edits a role."""
    return CATALOGUE


@router.get("/api/roles")
def roles(caller: Annotated[Caller, needs("staff.roles.view")]):
    rows = caller.db.execute(
        "SELECT r.id, r.name, r.is_owner, r.permissions, "
        "       (SELECT count(*) FROM users u WHERE u.role_id = r.id AND u.active) AS people "
        "FROM roles r ORDER BY r.is_owner DESC, r.name"
    ).fetchall()
    return [{**row, "permissions": sorted(held_by(row))} for row in rows]


@router.post("/api/roles", status_code=201)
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


@router.patch("/api/roles/{role_id}", status_code=204)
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


@router.delete("/api/roles/{role_id}", status_code=204)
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
    store_id: UUID | None = None  # Without one, the person works in every store.
    password: Password


class UserEdit(BaseModel):
    name: Name = None
    role_id: UUID = None
    store_id: UUID | None = None
    active: bool = None


class NewPassword(BaseModel):
    password: Password


EditPeople = Annotated[Caller, needs("staff.people.edit")]


def refuse_senior_user(caller: Caller, user_id: UUID) -> None:
    role = caller.db.execute(
        "SELECT r.is_owner, r.permissions, u.store_id FROM users u "
        "JOIN roles r ON r.id = u.role_id WHERE u.id = %s", (user_id,)
    ).fetchone()
    if not role or (caller.home and role["store_id"] != caller.home):
        raise HTTPException(404, "Not found")
    refuse_more_access(caller, role)


def refuse_other_store(caller: Caller, store_id: UUID | None) -> None:
    if caller.home and store_id != caller.home:
        raise HTTPException(403, "You can only add people to your own store")
    if store_id and not caller.db.execute(
        "SELECT 1 FROM stores WHERE id = %s", (store_id,)
    ).fetchone():
        raise HTTPException(404, "No such store")


def check_owners(caller: Caller) -> None:
    owners = caller.db.execute(
        "SELECT count(*) FILTER (WHERE u.active) AS active, "
        "       count(*) FILTER (WHERE u.store_id IS NOT NULL) AS limited "
        "FROM users u JOIN roles r ON r.id = u.role_id WHERE r.is_owner"
    ).fetchone()
    if not owners["active"]:
        raise HTTPException(409, "The business needs at least one active owner")
    if owners["limited"]:
        raise HTTPException(409, "An owner always works in every store")


@router.get("/api/users")
def users(caller: Annotated[Caller, needs("staff.people.view")]):
    return caller.db.execute(
        "SELECT u.id, u.username, u.name, u.role_id, r.name AS role, u.active, u.store_id, "
        "       s.name AS store "
        "FROM users u JOIN roles r ON r.id = u.role_id LEFT JOIN stores s ON s.id = u.store_id "
        "WHERE %(home)s::uuid IS NULL OR u.store_id = %(home)s "
        "ORDER BY u.active DESC, u.name", {"home": caller.home},
    ).fetchall()


@router.post("/api/users", status_code=201)
def add_user(body: NewUser, caller: EditPeople):
    lock_staff(caller)
    refuse_more_access(caller, find_role(caller, body.role_id))
    refuse_other_store(caller, body.store_id)
    try:
        added = caller.db.execute(
            "INSERT INTO users (business_id, username, name, role_id, store_id, password_hash) "
            "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
            (caller.business_id, body.username, body.name, body.role_id, body.store_id,
             hash_password(body.password)),
        ).fetchone()
    except UniqueViolation:
        raise HTTPException(409, "This username is already taken") from None
    check_owners(caller)
    return added


@router.patch("/api/users/{user_id}", status_code=204)
def edit_user(user_id: UUID, body: UserEdit, caller: EditPeople):
    lock_staff(caller)
    refuse_senior_user(caller, user_id)
    if body.role_id:
        refuse_more_access(caller, find_role(caller, body.role_id))
    if "store_id" in body.model_fields_set:
        refuse_other_store(caller, body.store_id)
    update(caller, "users", user_id, body)
    check_owners(caller)
    if body.active is False:
        end_sessions(caller, user_id)


@router.post("/api/users/{user_id}/password", status_code=204)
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


@router.get("/api/changes")
def changes(
    caller: Annotated[Caller, needs("history.changes.view")],
    before_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
):
    """Newest first. For the next page, send the last id you received as before_id."""
    rows = caller.db.execute(
        "SELECT c.id, c.at, coalesce(u.name, 'RetailersWish support') AS by, c.action, "
        "       c.table_name, c.row_id, c.before, c.after "
        "FROM change_log c LEFT JOIN users u ON u.id = c.user_id "
        "WHERE (%(before)s::bigint IS NULL OR c.id < %(before)s) AND c.table_name = ANY(%(tables)s) "
        "ORDER BY c.id DESC LIMIT %(limit)s",
        {
            "before": before_id,
            "limit": limit,
            "tables": [table for table, view in HISTORY_NEEDS.items() if caller.permissions >= view],
        },
    ).fetchall()
    if not caller.can("items.cost.view"):
        for row in rows:
            for values in (row["before"], row["after"]):
                if row["table_name"] == "items" and values:
                    values.pop("cost", None)
    return rows
