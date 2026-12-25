"""A second step at sign-in: the code that an authenticator app on the person's phone shows.
Whoever turns it on is asked for it after the password, an emailed code or Google."""

import base64
import secrets
from typing import Annotated

from fastapi import APIRouter, HTTPException
from psycopg import Connection
from pydantic import BaseModel, StringConstraints

from app import vault
from app.core import SignedIn
from app.db import act_as
from app.security import matching_step, token_hash

router = APIRouter()

MAX_FAILURES = 10  # wrong codes for one person within 15 minutes
SPARE = 8
Code = Annotated[str, StringConstraints(strip_whitespace=True, max_length=20)]


def check(db: Connection, person: dict, code: str) -> tuple[int, str] | None:
    """What stops this person from coming in, or nothing. It is returned and not raised, so that
    the count of wrong codes is saved. Limits this transaction to the person's shop."""
    act_as(db, person["business_id"], person["user_id"])
    held = db.execute("SELECT secret, step, spare FROM two_steps WHERE user_id = %s FOR UPDATE", (person["user_id"],)).fetchone()
    if not held:
        return None
    who = ("two-step ", str(person["user_id"]))
    wrong = db.execute(
        "SELECT count(*) AS n FROM login_failures WHERE code = %s AND username = %s AND at > now() - interval '15 minutes'", who
    ).fetchone()["n"]
    if wrong >= MAX_FAILURES:
        return 429, "Too many wrong codes. Try again in 15 minutes."
    if not code:
        return 428, "Enter the code from your authenticator app"
    if step := matching_step(vault.decrypt(f"two-steps:{person['user_id']}", held["secret"]), code, held["step"]):
        db.execute("UPDATE two_steps SET step = %s WHERE user_id = %s", (step, person["user_id"]))
    elif (spare := spare_hash(code)) in [bytes(one) for one in held["spare"]]:
        db.execute("UPDATE two_steps SET spare = array_remove(spare, %s) WHERE user_id = %s", (spare, person["user_id"]))
    else:
        db.execute("INSERT INTO login_failures (code, username) VALUES (%s, %s)", who)
        return 401, "This code is wrong or was used before. Wait for the next one."
    db.execute("DELETE FROM login_failures WHERE code = %s AND username = %s", who)
    return None


def spare_hash(code: str) -> bytes:
    return token_hash("".join(filter(str.isalnum, code.lower())))


@router.get("/api/me/two-steps")
def offer(caller: SignedIn):
    """Whether it is on, or a new secret for the app. Nothing changes until a code from it comes back."""
    held = caller.db.execute("SELECT cardinality(spare) AS spare FROM two_steps WHERE user_id = %s", (caller.user_id,)).fetchone()
    return {"on": bool(held), "spare": held["spare"] if held else 0,
            "secret": None if held else base64.b32encode(secrets.token_bytes(20)).decode()}


class TurnOn(BaseModel):
    password: Annotated[str, StringConstraints(max_length=200)] = ""
    secret: Annotated[str, StringConstraints(pattern=r"^[A-Z2-7]{32}$")]
    code: Code


def turn_on(caller: SignedIn, body: TurnOn) -> dict:
    """The spare codes are shown once. Only their hashes stay here."""
    if not (step := matching_step(body.secret, body.code, 0)):
        raise HTTPException(400, "This code does not match. Check the clock of your phone.")
    # No letters that look alike, because these are written on paper.
    codes = ["-".join("".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(5)) for _ in range(2)) for _ in range(SPARE)]
    made = caller.db.execute(
        "INSERT INTO two_steps (user_id, business_id, secret, step, spare) VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
        (caller.user_id, caller.business_id, vault.encrypt(f"two-steps:{caller.user_id}", body.secret), step, [spare_hash(one) for one in codes]))
    if not made.rowcount:
        raise HTTPException(409, "Codes at sign-in are on already")
    return {"spare": codes}


def turn_off(db: Connection, user_id) -> bool:
    return bool(db.execute("DELETE FROM two_steps WHERE user_id = %s", (user_id,)).rowcount)
