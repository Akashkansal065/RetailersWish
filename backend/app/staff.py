"""Business details, stores, roles, staff and the change history."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Cookie, HTTPException, Query
from psycopg import Connection
from psycopg.errors import CheckViolation, ForeignKeyViolation, UniqueViolation
from pydantic import AfterValidator, BaseModel, Field, StringConstraints

from app import two_steps
from app.core import Caller, every_store, held_by, needs, update
from app.fields import (
    Address,
    City,
    Gstin,
    Licence,
    LoginEmail,
    LoginPhone,
    Name,
    Note,
    Paise,
    Password,
    Phone,
    Pincode,
    StateCode,
    Username,
)
from app.messages import ways
from app.permissions import (
    ALL,
    CATALOGUE,
    FIELD_SALESPERSON,
    HISTORY_NEEDS,
    complete,
    without_tabs,
)
from app.registrations import of_store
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


# In the Edit models a field may be left out. Only gstin and usual_credit may be sent as null.
Terms = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]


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
    online_pay: bool = None
    medical: bool = None
    link_orders: bool = None
    share_products: bool = None
    distributor: bool = None
    rx_ask: Literal["all", "H1"] = None
    scale_prefix: Annotated[str, StringConstraints(pattern=r"^(2[1-9])?$")] = None
    scale_holds: Literal["weight", "price"] = None
    visit_places: bool = None
    let_go_limit: Paise = None
    usual_credit: Paise | None = None
    overdue_ignore: Paise = None
    stock_check: Literal["off", "warn", "stop"] = None
    hsn_digits: Literal[4, 6] = None
    point_days: Annotated[int, Field(ge=30, le=3650)] | None = None
    late_bp: Annotated[int, Field(ge=0, le=6000)] = None
    late_free: Annotated[int, Field(ge=0, le=365)] = None
    late_marks: Annotated[int, Field(ge=1, le=31)] | None = None
    quote_terms: Terms = None
    order_terms: Terms = None


@router.get("/api/business")
def business(caller: Annotated[Caller, needs("business.details.view")], whole: bool = False):
    """With the GSTIN and state of the store that is chosen, unless whole asks for the business's own."""
    found = caller.db.execute(
        "SELECT id, code, name, gst_scheme, gstin, state_code, phone, bill_footer, discount_limit, "
        "       credit_days, point_spend, point_value, upi_id, online, online_note, online_pay, link_orders, share_products, "
        "       medical, distributor, rx_ask, scale_prefix, scale_holds, visit_places, "
        "       let_go_limit, usual_credit, overdue_ignore, stock_check, hsn_digits, point_days, late_bp, late_free, late_marks, quote_terms, order_terms, "
        "       (privacy_name || privacy_phone || privacy_email) <> '' AS privacy "
        "FROM businesses"
    ).fetchone()
    return found if whole or not caller.store else found | of_store(caller, caller.store)


def check_gstins(caller: Caller) -> None:
    """All GSTINs of a business have its PAN in them, and share its scheme (section 10(2) of the CGST Act)."""
    main = caller.db.execute("SELECT gstin FROM businesses").fetchone()["gstin"]
    for row in caller.db.execute("SELECT name, gstin FROM stores WHERE gstin IS NOT NULL"):
        if not main:
            raise HTTPException(409, f"{row['name']} has a GSTIN of its own. Take it out under Stores first.")
        if row["gstin"][2:12] != main[2:12]:
            raise HTTPException(422, f"The GSTIN of {row['name']} must have the same PAN as that of the business, {main[2:12]}")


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
    if {"gstin", "gst_scheme"} & body.model_fields_set:
        check_gstins(caller)
    if body.distributor and not before["distributor"]:
        # Ready to give to the people who take orders outside. The shop may change it.
        caller.db.execute(
            "INSERT INTO roles (business_id, name, permissions) VALUES (%s, 'Field salesperson', %s) "
            "ON CONFLICT DO NOTHING", (caller.business_id, sorted(FIELD_SALESPERSON)),
        )


@router.get("/api/first-steps")
def first_steps(caller: Annotated[Caller, needs("business.details.edit")]):
    """What a new shop has done already. The screen knows about the printer, which belongs to a device."""
    return caller.db.execute(
        "SELECT (b.phone <> '') AS details, EXISTS (SELECT FROM stores WHERE address <> '') AS address, "
        "  EXISTS (SELECT FROM items) AS items, EXISTS (SELECT FROM stock_totals) AS stock, "
        "  EXISTS (SELECT FROM parties WHERE kind = 'customer') AS customers, "
        "  EXISTS (SELECT FROM documents WHERE kind = 'sale') AS bill, (SELECT count(*) > 1 FROM users) AS staff "
        "FROM businesses b").fetchone()


class NewStore(BaseModel):
    name: Name
    address: Address = ""
    city: City = ""
    pincode: Pincode = ""
    drug_licence: Licence = ""
    pharmacist: Licence = ""
    fssai: Licence = ""
    drug_licence_until: date | None = None
    fssai_until: date | None = None
    gstin: Gstin | None = None  # when it is another one than the business has


class StoreEdit(BaseModel):
    name: Name = None
    address: Address = None
    city: City = None
    pincode: Pincode = None
    drug_licence: Licence = None
    pharmacist: Licence = None
    fssai: Licence = None
    drug_licence_until: date | None = None
    fssai_until: date | None = None
    gstin: Gstin | None = None


@router.get("/api/stores")
def stores(caller: Annotated[Caller, needs("stores.list.view")]):
    return caller.db.execute(
        "SELECT id, name, address, city, pincode, drug_licence, pharmacist, fssai, drug_licence_until, fssai_until, gstin FROM stores ORDER BY name"
    ).fetchall()


@router.post("/api/stores", status_code=201)
def add_store(body: NewStore, caller: Annotated[Caller, needs("stores.list.edit")]):
    lock_staff(caller)
    refuse_over_limit(caller, "stores")
    try:
        values = body.model_dump() | {"business_id": caller.business_id}
        added = caller.db.execute(
            f"INSERT INTO stores ({', '.join(values)}) "
            f"VALUES ({', '.join(['%s'] * len(values))}) RETURNING id", list(values.values()),
        ).fetchone()
    except UniqueViolation:
        raise HTTPException(409, "Another store has this name") from None
    check_gstins(caller)
    return added


@router.patch("/api/stores/{store_id}", status_code=204)
def edit_store(
    store_id: UUID, body: StoreEdit, caller: Annotated[Caller, needs("stores.list.edit")]
):
    before = of_store(caller, store_id)
    try:
        update(caller, "stores", store_id, body)
    except UniqueViolation:
        raise HTTPException(409, "Another store has this name") from None
    if "gstin" not in body.model_fields_set:
        return
    check_gstins(caller)
    after = of_store(caller, store_id)
    if before["gstin"] == after["gstin"]:
        return
    # Its earlier bills would move to the returns of another GSTIN. A typing mistake can be put right.
    with every_store(caller):
        used = caller.db.execute(
            "SELECT EXISTS (SELECT FROM documents WHERE store_id = %(store)s AND gst_scheme <> 'unregistered') "
            "  OR EXISTS (SELECT FROM transfers WHERE %(store)s IN (from_store, to_store)) AS yes", {"store": store_id}).fetchone()["yes"]
    alone = body.gstin and before["gstin"] != caller.db.execute("SELECT gstin FROM businesses").fetchone()["gstin"]
    if used and not (alone and before["state_code"] == after["state_code"]):
        raise HTTPException(409, "This store already has bills under its GSTIN, and their returns stay with it. Add a new store for the new GSTIN.")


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
    discount_limit: Annotated[int, Field(ge=0, le=100)] | None = None  # None for the shop's own


class RoleEdit(BaseModel):
    name: Name = None
    permissions: Permissions = None
    discount_limit: Annotated[int, Field(ge=0, le=100)] | None = None


def refuse_over_limit(caller: Caller, what: Literal["users", "stores"]) -> None:
    """Whether the plan and its add-ons have room for one more."""
    most = caller.db.execute(
        "SELECT max_users AS users, max_stores AS stores FROM subscription_rights").fetchone()
    now = caller.db.execute(
        "SELECT count(*) AS n FROM stores" if what == "stores"
        else "SELECT count(*) AS n FROM users WHERE active"
    ).fetchone()["n"]
    if most[what] is not None and now >= most[what]:
        label = {"users": "people who can sign in", "stores": "stores"}[what]
        raise HTTPException(
            402, f"Your subscription has room for {most[what]} {label}. For more, buy an add-on or a "
                 "larger plan under Subscription.")


def lock_staff(caller: Caller) -> None:
    """One staff or role change at a time, so each check below sees the latest state."""
    caller.db.execute("SELECT FROM businesses FOR UPDATE")


def refuse_more_access(caller: Caller, role: dict) -> None:
    """Nobody may give, change or take over access that they do not have themselves."""
    if (role["is_owner"] and not caller.is_owner) or not held_by(role) <= caller.role_permissions:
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
    """Every feature, tab and action of the shop's plan, for the screen that edits a role."""
    left_out = caller.db.execute(
        "SELECT left_out FROM subscription_rights").fetchone()["left_out"]
    offered = without_tabs(ALL, left_out)
    shown = {
        feature: {**entry, "tabs": {
            tab: details for tab, details in entry["tabs"].items()
            if any(f"{feature}.{tab}.{action}" in offered for action in details["actions"])
        }} for feature, entry in CATALOGUE.items()
    }
    return {feature: entry for feature, entry in shown.items() if entry["tabs"]}


@router.get("/api/roles")
def roles(caller: Annotated[Caller, needs("staff.roles.view")]):
    rows = caller.db.execute(
        "SELECT r.id, r.name, r.is_owner, r.permissions, r.discount_limit, "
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
            "INSERT INTO roles (business_id, name, permissions, discount_limit) VALUES (%s, %s, %s, %s) RETURNING id",
            (caller.business_id, body.name, body.permissions, body.discount_limit),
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
    email: LoginEmail | None = None  # An address lets the person in with a code or Google,
    phone: LoginPhone | None = None  # and then they can do without a password.
    password: Password | None = None


class UserEdit(BaseModel):
    name: Name = None
    email: LoginEmail | None = None
    phone: LoginPhone | None = None
    role_id: UUID = None
    store_id: UUID | None = None
    active: bool = None


class NewPassword(BaseModel):
    password: Password


EditPeople = Annotated[Caller, needs("staff.people.edit")]


def refuse_senior_user(caller: Caller, user_id: UUID) -> dict:
    role = caller.db.execute(
        "SELECT r.is_owner, r.permissions, u.store_id, u.active FROM users u "
        "JOIN roles r ON r.id = u.role_id WHERE u.id = %s AND u.removed_at IS NULL", (user_id,)
    ).fetchone()
    if not role or (caller.home and role["store_id"] != caller.home):
        raise HTTPException(404, "Not found")
    refuse_more_access(caller, role)
    return role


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
        "       u.email, u.phone, u.google_email, u.password_hash IS NOT NULL AS has_password, "
        "       s.name AS store, u.blocked_reason, "
        "       (SELECT max(x.last_seen) FROM sessions x WHERE x.user_id = u.id) AS last_seen "
        "FROM users u JOIN roles r ON r.id = u.role_id LEFT JOIN stores s ON s.id = u.store_id "
        "WHERE u.removed_at IS NULL AND (%(home)s::uuid IS NULL OR u.store_id = %(home)s) "
        "ORDER BY u.active DESC, u.name", {"home": caller.home},
    ).fetchall()


@router.post("/api/users", status_code=201)
def add_user(body: NewUser, caller: EditPeople):
    lock_staff(caller)
    refuse_over_limit(caller, "users")
    refuse_more_access(caller, find_role(caller, body.role_id))
    refuse_other_store(caller, body.store_id)
    if not body.password:
        ready = ways(caller.db)
        if not (body.email and (ready["email"] or ready["google"])) and not (body.phone and ready["phone"]):
            raise HTTPException(422, "Give this person a password")
    try:
        added = caller.db.execute(
            "INSERT INTO users (business_id, username, name, role_id, store_id, email, phone, password_hash) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (caller.business_id, body.username, body.name, body.role_id, body.store_id, body.email, body.phone,
             body.password and hash_password(body.password)),
        ).fetchone()
    except UniqueViolation as taken:
        raise HTTPException(409, taken_text(taken)) from None
    check_owners(caller)
    return added


def taken_text(error: UniqueViolation) -> str:
    rule = error.diag.constraint_name or ""
    for kind, label in (("email", "email address"), ("phone", "phone number")):
        if kind in rule:
            return f"Someone else in this shop uses this {label}"
    return "This username is already taken"


def set_addresses(caller: Caller, user_id: UUID, body: UserEdit) -> None:
    """A new address is not proven yet, and the old one must no longer open the login."""
    held = caller.db.execute("SELECT email, phone FROM users WHERE id = %s", (user_id,)).fetchone()
    changed = [kind for kind in ("email", "phone")
               if kind in body.model_fields_set and getattr(body, kind) != held[kind]]
    if changed and user_id == caller.user_id:
        raise HTTPException(409, "Change your own email address and phone under My account")
    for kind in changed:
        caller.db.execute(
            f"UPDATE users SET {kind} = %s, {kind}_verified_at = NULL WHERE id = %s", (getattr(body, kind), user_id))
    if "email" in changed:
        caller.db.execute("UPDATE users SET google_sub = NULL, google_email = NULL WHERE id = %s", (user_id,))


@router.patch("/api/users/{user_id}", status_code=204)
def edit_user(user_id: UUID, body: UserEdit, caller: EditPeople):
    lock_staff(caller)
    person = refuse_senior_user(caller, user_id)
    if body.active and not person["active"]:
        refuse_over_limit(caller, "users")
    if body.role_id:
        refuse_more_access(caller, find_role(caller, body.role_id))
    if "store_id" in body.model_fields_set:
        refuse_other_store(caller, body.store_id)
    try:
        set_addresses(caller, user_id, body)
    except UniqueViolation as taken:
        raise HTTPException(409, taken_text(taken)) from None
    update(caller, "users", user_id, body, but=("email", "phone"))
    check_owners(caller)
    if body.active is False:
        end_sessions(caller, user_id)


@router.delete("/api/users/{user_id}", status_code=204)
def remove_user(user_id: UUID, caller: EditPeople):
    lock_staff(caller)
    refuse_senior_user(caller, user_id)
    if user_id == caller.user_id:
        raise HTTPException(409, "You cannot remove yourself")
    take_out(caller.db, user_id)
    check_owners(caller)


def take_out(db: Connection, user_id: UUID) -> None:
    """Bills and history keep the person's name, so the row stays. The username is free again."""
    db.execute(
        "UPDATE users SET active = false, removed_at = now(), "
        "  username = 'removed-' || left(replace(id::text, '-', ''), 30), email = NULL, phone = NULL, "
        "  email_verified_at = NULL, phone_verified_at = NULL, google_sub = NULL, google_email = NULL WHERE id = %s", (user_id,),
    )
    db.execute("DELETE FROM sessions WHERE user_id = %s", (user_id,))


@router.post("/api/users/{user_id}/password", status_code=204)
def reset_password(user_id: UUID, body: NewPassword, caller: EditPeople):
    lock_staff(caller)
    refuse_senior_user(caller, user_id)
    set_password(caller, user_id, body.password)
    if user_id != caller.user_id:
        two_steps.turn_off(caller.db, user_id)  # Their phone may be what is lost.
    end_sessions(caller, user_id)


def set_password(caller: Caller, user_id: UUID, password: str) -> None:
    done = caller.db.execute(
        "UPDATE users SET password_hash = %s, new_password_due = false WHERE id = %s", (hash_password(password), user_id)
    )
    if not done.rowcount:
        raise HTTPException(404, "Not found")


# ---- Sign-ins ----


@router.get("/api/sign-ins")
def sign_ins(caller: Annotated[Caller, needs("staff.signins.view")]):
    """The latest, with wrong passwords. They are kept for a year."""
    return caller.db.execute(
        "SELECT i.id, i.at, i.ok, i.how, i.ip, i.device, u.name FROM sign_ins i "
        "JOIN users u ON u.id = i.user_id ORDER BY i.id DESC LIMIT 1000"
    ).fetchall()


@router.get("/api/sessions")
def open_sessions(
    caller: Annotated[Caller, needs("staff.signins.view")], session: Annotated[str, Cookie()],
):
    return caller.db.execute(
        "SELECT x.id, x.created_at, x.last_seen, x.ip, x.device, u.name, x.token_hash = %s AS mine "
        "FROM sessions x JOIN users u ON u.id = x.user_id WHERE x.expires_at > now() "
        "ORDER BY x.last_seen DESC", (token_hash(session),),
    ).fetchall()


@router.delete("/api/sessions/{session_id}", status_code=204)
def sign_out_device(session_id: UUID, caller: Annotated[Caller, needs("staff.signins.edit")]):
    found = caller.db.execute("SELECT user_id FROM sessions WHERE id = %s", (session_id,)).fetchone()
    if not found:
        raise HTTPException(404, "This device is already signed out")
    refuse_senior_user(caller, found["user_id"])
    caller.db.execute("DELETE FROM sessions WHERE id = %s", (session_id,))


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
                    values.pop("avg_cost", None)
    return rows
