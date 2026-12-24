"""Commands for whoever runs the server. They need ADMIN_DATABASE_URL.

python -m app.admin create-business --code sharma-kirana --name "Sharma Kirana" \
    --owner "Anita Sharma" --username anita
python -m app.admin reset-password --code sharma-kirana --username anita
"""

import argparse
import os
import sys
from getpass import getpass

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from pydantic import TypeAdapter, ValidationError

from app.fields import Name, Password, ShopCode, Username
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


def create_business(db, code: str, name: str, owner: str, username: str, password: str) -> None:
    """A new shop with one store, the starter roles and one owner."""
    business = db.execute(
        "INSERT INTO businesses (code, name) VALUES (%s, %s) RETURNING id", (code, name)
    ).fetchone()[0]
    db.execute("INSERT INTO stores (business_id, name) VALUES (%s, %s)", (business, name))
    for role, permissions in STARTER_ROLES.items():
        db.execute(
            "INSERT INTO roles (business_id, name, is_owner, permissions) VALUES (%s, %s, %s, %s)",
            (business, role, role == "Owner", [] if role == "Owner" else sorted(permissions)),
        )
    db.execute(
        "INSERT INTO users (business_id, username, name, password_hash, role_id) "
        "SELECT business_id, %s, %s, %s, id FROM roles WHERE business_id = %s AND is_owner",
        (username, owner, hash_password(password), business),
    )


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
    print("Password changed. The user is signed out everywhere.")


def web_login(db, args) -> None:
    """Create the limited database login that DATABASE_URL names, or update its password."""
    login = conninfo_to_dict(os.environ["DATABASE_URL"])
    name, password = sql.Identifier(login["user"]), sql.Literal(login["password"])
    if not db.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (login["user"],)).fetchone():
        db.execute(sql.SQL("CREATE ROLE {} LOGIN IN ROLE retailerswish_app").format(name))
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
    commands.add_parser("web-login").set_defaults(run=web_login)
    args = parser.parse_args()
    with psycopg.connect(os.environ["ADMIN_DATABASE_URL"]) as db:
        args.run(db, args)


if __name__ == "__main__":
    main()
