"""The people who run the service, and what each of them may do."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException
from psycopg.errors import ForeignKeyViolation, UniqueViolation
from pydantic import AfterValidator, BaseModel

from app.fields import Name, Password, Username
from app.panel.core import Member, held_by, needs
from app.panel.permissions import ALL, CATALOGUE, complete
from app.security import hash_password

router = APIRouter()

SeePeople = Annotated[Member, needs("team.people.view")]
EditPeople = Annotated[Member, needs("team.people.edit")]
SeeRoles = Annotated[Member, needs("team.roles.view", "team.people.edit")]
EditRoles = Annotated[Member, needs("team.roles.edit")]


def known(permissions: list[str]) -> list[str]:
    if unknown := set(permissions) - ALL:
        raise ValueError(f"unknown permissions: {', '.join(sorted(unknown))}")
    return permissions


class Role(BaseModel):
    name: Name
    permissions: Annotated[list[str], AfterValidator(known), AfterValidator(complete)]


def lock(member: Member) -> None:
    member.db.execute("SELECT pg_advisory_xact_lock(hashtextextended('panel team', 0))")


def refuse_more_access(member: Member, role: dict) -> None:
    """Nobody may give, change or take over access that they do not have themselves."""
    if (role["is_owner"] and not member.is_owner) or not held_by(role) <= member.permissions:
        raise HTTPException(403, "This role has more access than yours")


def find_role(member: Member, role: UUID) -> dict:
    row = member.db.execute("SELECT name, is_owner, permissions FROM panel_roles WHERE id = %s", (role,)).fetchone()
    if not row:
        raise HTTPException(404, "No such role")
    return row


@router.get("/api/permissions")
def permission_list(member: SeeRoles):
    return CATALOGUE


@router.get("/api/roles")
def roles(member: SeeRoles):
    rows = member.db.execute(
        "SELECT r.id, r.name, r.is_owner, r.permissions, "
        "  (SELECT count(*) FROM panel_users u WHERE u.role_id = r.id AND u.active) AS people "
        "FROM panel_roles r ORDER BY r.is_owner DESC, r.name").fetchall()
    return [{**row, "permissions": sorted(held_by(row))} for row in rows]


@router.post("/api/roles", status_code=201)
def add_role(body: Role, member: EditRoles):
    lock(member)
    refuse_more_access(member, {"is_owner": False, "permissions": body.permissions})
    try:
        added = member.db.execute(
            "INSERT INTO panel_roles (name, permissions) VALUES (%s, %s) RETURNING id",
            (body.name, body.permissions)).fetchone()
    except UniqueViolation:
        raise HTTPException(409, "Another role has this name") from None
    member.log("Added a role", name=body.name, permissions=body.permissions)
    return added


@router.patch("/api/roles/{role}", status_code=204)
def edit_role(role: UUID, body: Role, member: EditRoles):
    lock(member)
    old = find_role(member, role)
    if old["is_owner"]:
        raise HTTPException(409, "The owner role always has full access and cannot be changed")
    refuse_more_access(member, old)
    refuse_more_access(member, {"is_owner": False, "permissions": body.permissions})
    try:
        member.db.execute(
            "UPDATE panel_roles SET name = %s, permissions = %s WHERE id = %s", (body.name, body.permissions, role))
    except UniqueViolation:
        raise HTTPException(409, "Another role has this name") from None
    member.log(f"Changed the role {old['name']}", name=body.name,
               gave=sorted(set(body.permissions) - set(old["permissions"])),
               took_away=sorted(set(old["permissions"]) - set(body.permissions)))


@router.delete("/api/roles/{role}", status_code=204)
def delete_role(role: UUID, member: EditRoles):
    lock(member)
    old = find_role(member, role)
    if old["is_owner"]:
        raise HTTPException(409, "The owner role cannot be deleted")
    refuse_more_access(member, old)
    try:
        member.db.execute("DELETE FROM panel_roles WHERE id = %s", (role,))
    except ForeignKeyViolation:
        raise HTTPException(409, "Move everyone to another role first") from None
    member.log("Deleted a role", name=old["name"])


@router.get("/api/people")
def people(member: SeePeople):
    return member.db.execute(
        "SELECT u.id, u.username, u.name, u.role_id, r.name AS role, u.active, u.totp IS NOT NULL AS two_steps, "
        "  (SELECT max(s.last_seen) FROM panel_sessions s WHERE s.user_id = u.id) AS last_seen "
        "FROM panel_users u JOIN panel_roles r ON r.id = u.role_id ORDER BY u.active DESC, u.name").fetchall()


class NewPerson(BaseModel):
    username: Username
    name: Name
    role_id: UUID
    password: Password


class PersonEdit(BaseModel):
    name: Name
    role_id: UUID
    active: bool


class NewPassword(BaseModel):
    password: Password


@router.post("/api/people", status_code=201)
def add_person(body: NewPerson, member: EditPeople):
    lock(member)
    role = find_role(member, body.role_id)
    refuse_more_access(member, role)
    try:
        added = member.db.execute(
            "INSERT INTO panel_users (username, name, role_id, password_hash) VALUES (%s, %s, %s, %s) RETURNING id",
            (body.username, body.name, body.role_id, hash_password(body.password))).fetchone()
    except UniqueViolation:
        raise HTTPException(409, "This username is already taken") from None
    member.log("Added a person to our team", name=body.name, role=role["name"])
    return added


def refuse_senior(member: Member, person: UUID) -> dict:
    row = member.db.execute(
        "SELECT u.name, u.active, r.is_owner, r.permissions, r.name AS role FROM panel_users u "
        "JOIN panel_roles r ON r.id = u.role_id WHERE u.id = %s", (person,)).fetchone()
    if not row:
        raise HTTPException(404, "No such person")
    refuse_more_access(member, row)
    return row


@router.patch("/api/people/{person}", status_code=204)
def edit_person(person: UUID, body: PersonEdit, member: EditPeople):
    lock(member)
    old = refuse_senior(member, person)
    role = find_role(member, body.role_id)
    refuse_more_access(member, role)
    member.db.execute(
        "UPDATE panel_users SET name = %s, role_id = %s, active = %s WHERE id = %s",
        (body.name, body.role_id, body.active, person))
    if not member.db.execute(
        "SELECT 1 FROM panel_users u JOIN panel_roles r ON r.id = u.role_id WHERE r.is_owner AND u.active"
    ).fetchone():
        raise HTTPException(409, "The panel needs at least one active owner")
    if not body.active:
        member.db.execute("DELETE FROM panel_sessions WHERE user_id = %s", (person,))
    member.log("Changed a person on our team", name=[old["name"], body.name], role=[old["role"], role["name"]],
               can_sign_in=[old["active"], body.active])


@router.post("/api/people/{person}/password", status_code=204)
def set_password(person: UUID, body: NewPassword, member: EditPeople):
    """Also removes their authenticator app, for when the phone is lost."""
    lock(member)
    old = refuse_senior(member, person)
    member.db.execute(
        "UPDATE panel_users SET password_hash = %s, totp = NULL WHERE id = %s", (hash_password(body.password), person))
    member.db.execute("DELETE FROM panel_sessions WHERE user_id = %s", (person,))
    member.log("Set a new password for our team", name=old["name"])
