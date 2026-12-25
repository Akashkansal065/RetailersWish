"""Commands for whoever runs the server. They need ADMIN_DATABASE_URL.

python -m app.admin create-business --code sharma-kirana --name "Sharma Kirana" \
    --owner "Anita Sharma" --username anita
python -m app.admin reset-password --code sharma-kirana --username anita
python -m app.admin panel-owner --username mayank --name Mayank
python -m app.admin change-secrets-key
"""

import argparse
import json
import os
import sys
from getpass import getpass
from uuid import UUID

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import scalar_row
from pydantic import TypeAdapter, ValidationError

from app import vault
from app.fields import Name, Password, ShopCode, Username
from app.panel.permissions import STARTER_ROLES as PANEL_ROLES
from app.permissions import STARTER_ROLES
from app.security import hash_password


def clean(kind, value: str, label: str) -> str:
    try:
        return TypeAdapter(kind).validate_python(value)
    except ValidationError as error:
        sys.exit(f"{label}: {error.errors()[0]['msg']}")


def ask_password() -> str:
    if not sys.stdin.isatty():
        return clean(Password, sys.stdin.readline().rstrip("\n"), "Password")
    password = clean(Password, getpass("Password: "), "Password")
    if getpass("Same password again: ") != password:
        sys.exit("The two passwords are different")
    return password


def run_create_business(db, args) -> None:
    code = clean(ShopCode, args.code, "Shop code")
    username = clean(Username, args.username, "Username")
    name = clean(Name, args.name, "Name")
    owner = clean(Name, args.owner, "Owner")
    try:
        create_business(db, code, name, owner, username, ask_password())
    except psycopg.errors.UniqueViolation:
        sys.exit(f"The shop code {code} is already taken")
    print(f"Created {name}. Sign in with shop code {code} and username {username}.")


def create_business(db, code: str, name: str, owner: str, username: str, password: str) -> UUID:
    """A new shop with one store, the starter roles and one owner. Its subscription has no
    end until someone gives it one."""
    roles = {role: sorted(held) for role, held in STARTER_ROLES.items() if role != "Owner"}
    with db.cursor(row_factory=scalar_row) as cursor:
        return cursor.execute(
            "SELECT open_shop(%s, %s, %s, %s, %s, %s)",
            (code, name, owner, username, hash_password(password), json.dumps(roles)),
        ).fetchone()


def reset_password(db, args) -> None:
    password = ask_password()
    user = db.execute(
        "UPDATE users u SET password_hash = %s FROM businesses b "
        "WHERE b.id = u.business_id AND b.code = %s AND u.username = %s RETURNING u.id",
        (hash_password(password), args.code.lower(), args.username.lower()),
    ).fetchone()
    if not user:
        sys.exit("No such user")
    db.execute("DELETE FROM sessions WHERE user_id = %s", user)
    db.execute("DELETE FROM two_steps WHERE user_id = %s", user)  # Their phone may be what is lost.
    print("Password changed. The user is signed out everywhere.")


def panel_owner(db, args) -> None:
    """The first person in the service's own panel, or a new password for them. This also
    removes their authenticator app, so it helps when a phone is lost."""
    username = clean(Username, args.username, "Username")
    name = clean(Name, args.name or username, "Name")
    password = hash_password(ask_password())
    role = db.execute("SELECT id FROM panel_roles WHERE is_owner").fetchone()
    if not role:
        for title, permissions in PANEL_ROLES.items():
            db.execute(
                "INSERT INTO panel_roles (name, is_owner, permissions) VALUES (%s, %s, %s)",
                (title, title == "Owner", [] if title == "Owner" else sorted(permissions)),
            )
        role = db.execute("SELECT id FROM panel_roles WHERE is_owner").fetchone()
    user = db.execute(
        "INSERT INTO panel_users (username, name, password_hash, role_id) VALUES (%s, %s, %s, %s) "
        "ON CONFLICT (username) DO UPDATE SET password_hash = excluded.password_hash, "
        "  role_id = excluded.role_id, active = true, totp = NULL RETURNING id",
        (username, name, password, role[0]),
    ).fetchone()
    db.execute("DELETE FROM panel_sessions WHERE user_id = %s", user)
    print(f"Sign in to the panel with username {username}.")


def change_secrets_key(db, args) -> None:
    """Encrypt everything again with the first key in SECRETS_KEY. The old one must be second."""
    for name, value in db.execute("SELECT name, value FROM service_keys FOR UPDATE").fetchall():
        db.execute(
            "UPDATE service_keys SET value = %s WHERE name = %s",
            (vault.encrypt(name, vault.decrypt(name, value)), name),
        )
    for business, name, value in db.execute("SELECT business_id, name, value FROM shop_keys FOR UPDATE").fetchall():
        label = vault.of_shop(business, name)
        db.execute(
            "UPDATE shop_keys SET value = %s WHERE business_id = %s AND name = %s",
            (vault.encrypt(label, vault.decrypt(label, value)), business, name),
        )
    db.execute("DELETE FROM portal_sessions")  # They end within hours anyway.
    for user, value in db.execute(
        "SELECT id, totp FROM panel_users WHERE totp IS NOT NULL FOR UPDATE"
    ).fetchall():
        name = f"totp:{user}"
        db.execute(
            "UPDATE panel_users SET totp = %s WHERE id = %s",
            (vault.encrypt(name, vault.decrypt(name, value)), user),
        )
    for user, value in db.execute("SELECT user_id, secret FROM two_steps FOR UPDATE").fetchall():
        name = f"two-steps:{user}"
        db.execute("UPDATE two_steps SET secret = %s WHERE user_id = %s", (vault.encrypt(name, vault.decrypt(name, value)), user))
    print("Done. The old key can now be taken out of SECRETS_KEY.")


def web_login(db, args) -> None:
    """Create the limited database logins that DATABASE_URL and PANEL_DATABASE_URL name, or
    update their passwords."""
    for variable, group in (
        ("DATABASE_URL", "retailerswish_app"), ("PANEL_DATABASE_URL", "retailerswish_panel"),
    ):
        if variable not in os.environ:
            continue
        login = conninfo_to_dict(os.environ[variable])
        name, password = sql.Identifier(login["user"]), sql.Literal(login["password"])
        if not db.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (login["user"],)).fetchone():
            db.execute(sql.SQL("CREATE ROLE {} LOGIN IN ROLE {}").format(name, sql.Identifier(group)))
        db.execute(sql.SQL("ALTER ROLE {} PASSWORD {}").format(name, password))


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.admin")
    commands = parser.add_subparsers(required=True)
    create = commands.add_parser("create-business")
    for option in ("--code", "--name", "--owner", "--username"):
        create.add_argument(option, required=True)
    create.set_defaults(run=run_create_business)
    reset = commands.add_parser("reset-password")
    for option in ("--code", "--username"):
        reset.add_argument(option, required=True)
    reset.set_defaults(run=reset_password)
    panel = commands.add_parser("panel-owner")
    panel.add_argument("--username", required=True)
    panel.add_argument("--name")
    panel.set_defaults(run=panel_owner)
    commands.add_parser("change-secrets-key").set_defaults(run=change_secrets_key)
    commands.add_parser("web-login").set_defaults(run=web_login)
    args = parser.parse_args()
    with psycopg.connect(os.environ["ADMIN_DATABASE_URL"]) as db:
        args.run(db, args)


if __name__ == "__main__":
    main()
