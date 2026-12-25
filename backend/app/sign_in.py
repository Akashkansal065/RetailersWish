"""Every way into a shop: a password, a code by email or SMS, or Google.

A code and Google both end in a "proof": a short-lived cookie that says which address or
Google account the visitor has shown to be theirs. With it they sign in to one of the
shops where they work, open a new shop, or add the address to the login they already use.
"""

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Annotated, Literal
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Cookie, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from psycopg import Connection
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, StringConstraints, model_validator

from app import messages, two_steps, vault
from app.core import Caller, SignedIn
from app.db import act_as, transaction
from app.faults import report, visitor
from app.fields import LoginEmail, LoginPhone, Password, ShopCode, Username
from app.security import new_token, password_matches, token_hash
from app.staff import end_sessions, set_password

router = APIRouter()

SESSION_DAYS = 30
MAX_FAILURES = 10  # wrong passwords for one login within 15 minutes
MAX_TRIES = 5  # wrong codes before a new one is needed
PROOF_MINUTES = 15  # how long a proof lasts, and how long after a code no password is asked
PER_ADDRESS, PER_ADDRESS_DAY, PER_IP, PER_NEW_HOUR = 5, 15, 30, 200  # codes. All but the second in an hour
GOOGLE_PAGE = os.environ.get("GOOGLE_AUTH_URL", "https://accounts.google.com/o/oauth2/v2/auth")
LABELS = {"email": "email address", "phone": "phone number", "google": "Google account"}


def set_cookie(response: Response, name: str, value: str, seconds: int, **more) -> None:
    response.set_cookie(name, value, max_age=seconds, httponly=True, **{"samesite": "strict", **more},
                        secure=os.environ.get("INSECURE_COOKIES") != "1")


def why_closed(db: Connection, state: str, reason: str) -> str:
    """Only for people who gave the right password or a proof."""
    text = {
        "waiting": "Your shop is waiting for approval.",
        "blocked": "Your shop is blocked.",
        "closed": "Your shop's account is closed.",
        "person": "Your login is blocked.",
    }[state]
    support = db.execute("SELECT support_phone, support_email FROM service_settings").fetchone()
    contact = " or ".join(filter(None, support.values()))
    return " ".join(filter(None, [
        text, reason and f"Reason: {reason.rstrip('.')}.", contact and f"Contact support: {contact}"]))


def record(db: Connection, person: dict, ok: bool, how: str, request: Request) -> None:
    """For the shop's list of sign-ins. Limits this transaction to the person's shop."""
    act_as(db, person["business_id"], person["user_id"])
    db.execute("DELETE FROM sign_ins WHERE at < now() - interval '1 year'")
    db.execute(
        "INSERT INTO sign_ins (business_id, user_id, ok, how, ip, device) VALUES (%s, %s, %s, %s, %s, %s)",
        (person["business_id"], person["user_id"], ok, how, *visitor(request)))


def start_session(db: Connection, person: dict, how: str, request: Request, response: Response) -> None:
    token = new_token()
    act_as(db, person["business_id"], person["user_id"])
    db.execute("DELETE FROM sessions WHERE expires_at < now()")
    db.execute(
        "INSERT INTO sessions (token_hash, business_id, user_id, how, ip, device, expires_at) "
        "VALUES (%s, %s, %s, %s, %s, %s, now() + make_interval(days => %s))",
        (token_hash(token), person["business_id"], person["user_id"], how, *visitor(request), SESSION_DAYS))
    set_cookie(response, "session", token, SESSION_DAYS * 86400)


# ---- With a password ----


class Address(BaseModel):
    """Exactly one of the two."""
    email: LoginEmail | None = None
    phone: LoginPhone | None = None

    @model_validator(mode="after")
    def one(self):
        if (self.email is None) == (self.phone is None):
            raise ValueError("give an email address or a phone number")
        return self

    @property
    def kind(self) -> str:
        return "email" if self.email else "phone"

    @property
    def value(self) -> str:
        return self.email or self.phone


class Login(BaseModel):
    """A username needs a shop code. An address does not, unless it works in several shops."""
    shop_code: ShopCode | None = None
    username: Username | None = None
    email: LoginEmail | None = None
    phone: LoginPhone | None = None
    password: Annotated[str, StringConstraints(max_length=200)]
    code: two_steps.Code = ""  # from an authenticator app, for those who turned that on

    @model_validator(mode="after")
    def one(self):
        if sum(one is not None for one in (self.username, self.email, self.phone)) != 1:
            raise ValueError("give a username, an email address or a phone number")
        if self.username and not self.shop_code:
            raise ValueError("a username needs a shop code")
        return self


@router.post("/api/login")
def login(body: Login, request: Request, response: Response):
    """204 when signed in. 200 with a list when the password fits in several shops."""
    pool = request.app.state.pool
    # No shop code has a space, so an address never shares its count with a username.
    who = ((body.shop_code, body.username) if body.username
           else ("email ", body.email) if body.email else ("phone ", body.phone))
    with transaction(pool) as db:
        db.execute("DELETE FROM login_failures WHERE at < now() - interval '15 minutes'")
        failures = db.execute(
            "SELECT count(*) AS n FROM login_failures WHERE code = %s AND username = %s", who
        ).fetchone()["n"]
        if body.username:
            people = db.execute("SELECT * FROM find_login(%s, %s)", who).fetchall()
        else:
            people = db.execute(
                "SELECT * FROM find_people(%s, %s) WHERE %s::text IS NULL OR shop_code = %s",
                (who[0].strip(), who[1], body.shop_code, body.shop_code)).fetchall()
    if failures >= MAX_FAILURES:
        raise HTTPException(429, "Too many wrong passwords. Try again in 15 minutes.")

    fits = [one for one in people if password_matches(one["password_hash"], body.password)]
    if not people:
        password_matches(None, body.password)  # takes as long as for a login that exists
    if len(fits) > 1:
        return choices(fits)
    person = fits[0] if fits else None
    if person and person["state"] == "active":
        with transaction(pool) as db:
            stop = two_steps.check(db, person, body.code)
            if stop and stop[0] == 401:
                record(db, person, False, "password", request)
        if stop:
            raise HTTPException(*stop)
    with transaction(pool) as db:
        if not person:
            db.execute("INSERT INTO login_failures (code, username) VALUES (%s, %s)", who)
        for one in [person] if person else people:
            record(db, one, bool(person) and one["state"] == "active", "password", request)
    if not person:
        raise HTTPException(401, "The shop code, username or password is wrong" if body.username
                            else f"The {LABELS[who[0].strip()]} or password is wrong")
    if person["state"] != "active":
        with transaction(pool) as db:
            raise HTTPException(403, why_closed(db, person["state"], person["reason"]))
    response.status_code = 204
    with transaction(pool) as db:
        db.execute("DELETE FROM login_failures WHERE code = %s AND username = %s", who)
        start_session(db, person, "password", request, response)


def choices(people: list[dict]) -> dict:
    return {"people": [
        {"id": one["user_id"], **{key: one[key] for key in ("shop", "shop_code", "name", "role")}}
        for one in people]}


# ---- Codes ----


def new_code(db: Connection, kind: str, address: str, ip: str, known: bool, for_user: UUID | None = None,
             joining: bool = False) -> dict:
    """Counts the same way for an address that nobody uses, so the answer does not tell."""
    db.execute("SELECT pg_advisory_xact_lock(hashtextextended('codes', 0))")
    db.execute("DELETE FROM proofs WHERE at < now() - interval '1 day'")
    sent = db.execute(
        "SELECT count(*) FILTER (WHERE address = %(to)s) AS day, "
        "  count(*) FILTER (WHERE address = %(to)s AND at > now() - interval '1 hour') AS hour, "
        "  count(*) FILTER (WHERE address = %(to)s AND at > now() - interval '30 seconds') AS now, "
        "  count(*) FILTER (WHERE ip = %(ip)s AND at > now() - interval '1 hour') AS here "
        "FROM proofs WHERE kind <> 'google' AND (address = %(to)s OR ip = %(ip)s)", {"to": address, "ip": ip},
    ).fetchone()
    if sent["now"]:
        raise HTTPException(429, "A code was just sent. Wait 30 seconds before asking for another.")
    if sent["hour"] >= PER_ADDRESS or sent["day"] >= PER_ADDRESS_DAY or sent["here"] >= PER_IP:
        raise HTTPException(429, "Too many codes were asked for. Try again later, or use your password.")
    code, proof = f"{secrets.randbelow(1_000_000):06d}", secrets.token_hex(16)
    row = db.execute(
        "INSERT INTO proofs (id, kind, address, for_user, joining, code_mac, ip) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id",
        (proof, kind, address, for_user, joining, vault.mac(f"{UUID(proof)}{code}") if known else None, ip)).fetchone()
    return {"id": row["id"], "code": code}


def keys_or_refuse(db: Connection, kind: str) -> list[str]:
    keys = messages.keys_for(db, kind)
    if not keys:
        way = {"email": "Codes by email are", "phone": "Codes by SMS are", "google": "Google sign-in is"}[kind]
        raise HTTPException(409, f"{way} not set up yet. Use your password.")
    return keys


def send_or_refuse(kind: str, keys: list[str], to: str, code: str) -> None:
    try:
        messages.send_code(kind, keys, to, code)
    except messages.NotSent as problem:
        raise HTTPException(424, f"The code could not be sent: {problem}") from None


class AskCode(Address):
    purpose: Literal["sign-in", "sign-up"] = "sign-in"


@router.post("/api/codes", status_code=201)
def ask_code(body: AskCode, request: Request, later: BackgroundTasks):
    """Never says whether anyone uses this address."""
    pool, joining = request.app.state.pool, body.purpose == "sign-up"
    with transaction(pool) as db:
        keys = keys_or_refuse(db, body.kind)
        if joining:
            if db.execute("SELECT sign_up FROM service_settings").fetchone()["sign_up"] == "closed":
                raise HTTPException(403, "New shops cannot sign up here. Please contact us.")
            # Each SMS costs money, and here the address can be anyone's.
            lately = db.execute("SELECT count(*) AS n FROM proofs WHERE joining "
                                "AND at > now() - interval '1 hour'").fetchone()["n"]
            if lately >= PER_NEW_HOUR:
                raise HTTPException(429, "Too many new shops just now. Try again in an hour.")
        known = joining or bool(db.execute(
            "SELECT 1 FROM find_people(%s, %s)", (body.kind, body.value)).fetchone())
        made = new_code(db, body.kind, body.value, visitor(request)[0], known, joining=joining)
    if joining:
        send_or_refuse(body.kind, keys, body.value, made["code"])
    elif known:  # Afterwards, because the time that it takes would tell too.
        later.add_task(send_quietly, pool, body.kind, keys, body.value, made["code"])
    return {"id": made["id"]}


def send_quietly(pool, kind: str, keys: list[str], to: str, code: str) -> None:
    """The visitor must not see that this failed, but the people who run the service must."""
    try:
        messages.send_code(kind, keys, to, code)
    except messages.NotSent as problem:
        report(pool, "server", f"code by {kind} {problem}", "POST /api/codes", f"A code was not sent: {problem}", "")


class Code(BaseModel):
    code: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9]{3} ?[0-9]{3}$")]


@router.post("/api/codes/{code_id}", status_code=204)
def check_code(code_id: UUID, body: Code, request: Request, response: Response):
    pool, token, right = request.app.state.pool, new_token(), False
    with transaction(pool) as db:
        row = db.execute(
            "UPDATE proofs SET tries = tries + 1 WHERE id = %s AND kind <> 'google' AND proven_at IS NULL "
            "AND at > now() - make_interval(mins => %s) AND tries < %s RETURNING code_mac, tries",
            (code_id, messages.CODE_MINUTES, MAX_TRIES)).fetchone()
        if row and row["code_mac"]:
            right = hmac.compare_digest(row["code_mac"], vault.mac(f"{code_id}{body.code.replace(' ', '')}"))
        if right:
            db.execute("UPDATE proofs SET proven_at = now(), token_hash = %s, code_mac = NULL WHERE id = %s",
                       (token_hash(token), code_id))
    if not row:  # Outside the block above, so that the count of tries is kept.
        raise HTTPException(410, "This code no longer works. Ask for a new one.")
    if not right:
        raise HTTPException(400, "This code is wrong. Check the newest message.")
    set_cookie(response, "proof", token, PROOF_MINUTES * 60)


# ---- What a proof is good for ----


Held = Annotated[str | None, Cookie(alias="proof")]


def held_proof(db: Connection, token: str | None) -> dict | None:
    return token and db.execute(
        "SELECT * FROM proofs WHERE token_hash = %s AND proven_at > now() - make_interval(mins => %s) FOR UPDATE",
        (token_hash(token), PROOF_MINUTES)).fetchone()


def use_up(db: Connection, proof: dict) -> None:
    db.execute("DELETE FROM proofs WHERE id = %s", (proof["id"],))


def people_of(db: Connection, proof: dict) -> list[dict]:
    """The logins that this proof opens."""
    if proof["kind"] != "google":
        return db.execute("SELECT * FROM find_people(%s, %s)", (proof["kind"], proof["address"])).fetchall()
    found = db.execute("SELECT * FROM find_people('google', %s)", (proof["google_sub"],)).fetchall()
    if proof["trusted"]:
        # Where the account is connected to one login, it must not open another beside it.
        shops = {one["business_id"] for one in found}
        found += [one for one in db.execute(
            "SELECT * FROM find_people('email', %s)", (proof["address"],))
            if one["google_sub"] is None and one["business_id"] not in shops]
    return found


@router.get("/api/proof")
def show_proof(request: Request, proof: Held = None):
    with transaction(request.app.state.pool) as db:
        row = held_proof(db, proof)
        if not row:
            raise HTTPException(410, "That took too long. Please start again.")
        return {"kind": row["kind"], "address": row["address"], "name": row["name"],
                **choices([] if row["for_user"] else people_of(db, row))}


class Person(BaseModel):
    id: UUID
    code: two_steps.Code = ""


@router.post("/api/login/proof", status_code=204)
def login_with_proof(body: Person, request: Request, response: Response, proof: Held = None):
    pool, refusal = request.app.state.pool, None
    with transaction(pool) as db:
        row = held_proof(db, proof)
        if not row or row["for_user"]:
            raise HTTPException(410, "That took too long. Please start again.")
        person = next((one for one in people_of(db, row) if one["user_id"] == body.id), None)
        if not person:
            raise HTTPException(404, "No such login")
        if person["state"] != "active":
            refusal = 403, why_closed(db, person["state"], person["reason"])
        else:
            refusal = two_steps.check(db, person, body.code)
        if not refusal or refusal[0] != 428:
            record(db, person, not refusal, row["kind"], request)
        if not refusal:
            keep_address(db, person["user_id"], row)
            use_up(db, row)
            start_session(db, person, row["kind"], request, response)
    if refusal:
        raise HTTPException(*refusal)
    response.delete_cookie("proof")


def keep_address(db: Connection, user_id: UUID, proof: dict, replace: bool = False) -> None:
    """Write down that this person has shown an address to be theirs. The transaction must
    already be limited to their shop."""
    kind, address = proof["kind"], proof["address"]
    if kind == "google":
        db.execute(
            "UPDATE users SET google_sub = %s, google_email = %s WHERE id = %s AND (google_sub IS NULL OR %s)",
            (proof["google_sub"], address, user_id, replace))
    else:
        db.execute(f"UPDATE users SET {kind} = %s, {kind}_verified_at = now() "
                   f"WHERE id = %s AND (%s OR {kind}_verified_at IS NULL)", (address, user_id, replace))


# ---- Google ----
# https://developers.google.com/identity/openid-connect/openid-connect


def own_address(request: Request) -> str:
    return (os.environ.get("PUBLIC_URL") or str(request.base_url)).rstrip("/")


@router.get("/api/google")
def to_google(request: Request, then: Literal["sign-in", "account"] = "sign-in"):
    with transaction(request.app.state.pool) as db:
        client_id = keys_or_refuse(db, "google")[0]
    state, nonce, verifier = new_token(), new_token(), new_token()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    reply = RedirectResponse(f"{GOOGLE_PAGE}?" + urlencode({
        "client_id": client_id, "redirect_uri": f"{own_address(request)}/api/google/back", "response_type": "code",
        "scope": "openid email profile", "state": state, "nonce": nonce, "code_challenge": challenge,
        "code_challenge_method": "S256", "prompt": "select_account",  # A counter is shared by several people.
    }), 303)
    # Only a "lax" cookie comes along when Google sends the visitor back.
    set_cookie(reply, "google", f"{state}.{nonce}.{verifier}.{then}", 600, samesite="lax", path="/api/google")
    return reply


@router.get("/api/google/back")
def from_google(
    request: Request, state: str = "", code: str = "", error: str = "", google: Annotated[str, Cookie()] = "",
):
    parts = google.split(".")
    then = parts[3] if len(parts) == 4 and parts[3] == "account" else "google"
    reply = RedirectResponse(f"/#/{then}?google", 303)
    reply.delete_cookie("google", path="/api/google")
    if len(parts) != 4 or not state or not hmac.compare_digest(parts[0].encode(), state.encode()):
        problem = "late"  # Or somebody else's link, which must not sign anyone in.
    elif error or not code:
        problem = "cancelled"
    else:
        try:
            token = new_token()
            account = google_account(request, code, nonce=parts[1], verifier=parts[2])
            with transaction(request.app.state.pool) as db:
                db.execute("DELETE FROM proofs WHERE at < now() - interval '1 day'")
                db.execute(
                    "INSERT INTO proofs (kind, address, google_sub, name, trusted, ip, proven_at, token_hash) "
                    "VALUES ('google', %s, %s, %s, %s, %s, now(), %s)",
                    (*account, visitor(request)[0], token_hash(token)))
            set_cookie(reply, "proof", token, PROOF_MINUTES * 60)
            return reply
        except messages.NotSent as failure:
            report(request.app.state.pool, "server", f"google {failure}", "GET /api/google/back",
                   f"Google sign-in failed: {failure}", "")
            problem = "failed"
    reply.headers["location"] = f"/#/{then}?google={problem}"
    return reply


def google_account(request: Request, code: str, nonce: str, verifier: str) -> tuple[str, str, str, bool]:
    """The address, Google's number for the account, the name, and whether the address is
    surely theirs. The token comes straight from Google over HTTPS, and then OpenID Connect
    (3.1.3.7) does not ask for a check of its signature."""
    with transaction(request.app.state.pool) as db:
        keys = keys_or_refuse(db, "google")
    status, answer = messages.google_tokens(
        keys, code=code, code_verifier=verifier, redirect_uri=f"{own_address(request)}/api/google/back")
    if status != 200:
        raise messages.NotSent(f"Google says {str(answer.get('error', status))[:100]}")
    try:
        body = answer["id_token"].split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        if (claims["iss"] not in ("https://accounts.google.com", "accounts.google.com")
                or claims["aud"] != keys[0] or claims["exp"] < time.time()
                or not hmac.compare_digest(claims["nonce"].encode(), nonce.encode())):
            raise ValueError
        email, sub = str(claims["email"]).lower(), str(claims["sub"])
    except (KeyError, IndexError, ValueError, TypeError, AttributeError):
        raise messages.NotSent("Google's answer was not as expected") from None
    # Google runs Gmail and Workspace addresses. Any other address had this owner only on
    # the day that Google checked it, so it does not open a login by itself.
    trusted = email.endswith("@gmail.com") or bool(claims.get("email_verified") is True and claims.get("hd"))
    return email, sub, str(claims.get("name", ""))[:120], trusted


# ---- My own login ----


def prove_self(caller: Caller, session: str, password: str) -> None:
    """Someone who finds a counter signed in must not be able to take the login over. So a
    change to it needs the password, or a session that began with a code a moment ago."""
    row = caller.db.execute(
        "SELECT u.password_hash, s.how <> 'password' AND s.created_at > now() - make_interval(mins => %s) AS fresh "
        "FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = %s",
        (PROOF_MINUTES, token_hash(session))).fetchone()
    if row["fresh"]:
        return
    if not row["password_hash"]:
        raise HTTPException(400, "Please sign out and sign in again with a code or Google first")
    if not password_matches(row["password_hash"], password):
        raise HTTPException(400, "Your current password is wrong" if password else "Enter your current password")


Session = Annotated[str, Cookie()]


@router.get("/api/me/login")
def own_login(caller: SignedIn, session: Session):
    row = caller.db.execute(
        "SELECT u.email, u.email_verified_at IS NOT NULL AS email_proven, u.phone, "
        "  u.phone_verified_at IS NOT NULL AS phone_proven, u.google_email, u.daily_summary, u.password_hash IS NOT NULL AS has_password, "
        "  s.how <> 'password' AND s.created_at > now() - make_interval(mins => %s) AS fresh "
        "FROM users u JOIN sessions s ON s.user_id = u.id WHERE s.token_hash = %s",
        (PROOF_MINUTES, token_hash(session))).fetchone()
    return {**row, "ways": messages.ways(caller.db)}


class Summary(BaseModel):
    on: bool


@router.post("/api/me/summary", status_code=204)
def daily_summary(body: Summary, caller: SignedIn):
    """The day's figures by email every evening. The nightly job checks what the role allows."""
    if body.on and not caller.can("reports.sales.view"):
        raise HTTPException(403, "Your role does not allow seeing sales")
    caller.db.execute("UPDATE users SET daily_summary = %s WHERE id = %s", (body.on, caller.user_id))


class OwnPassword(BaseModel):
    current: str = ""
    new: Password


@router.post("/api/me/password", status_code=204)
def change_own_password(body: OwnPassword, caller: SignedIn, session: Session):
    prove_self(caller, session, body.current)
    set_password(caller, caller.user_id, body.new)
    end_sessions(caller, caller.user_id, keep=session)


@router.post("/api/me/codes", status_code=201)
def ask_own_code(body: Address, caller: SignedIn, request: Request):
    """To add an address, or a new one, to my login."""
    with transaction(request.app.state.pool) as db:  # Kept even when the sending fails, so it counts.
        keys = keys_or_refuse(db, body.kind)
        made = new_code(db, body.kind, body.value, visitor(request)[0], True, caller.user_id)
    send_or_refuse(body.kind, keys, body.value, made["code"])
    return {"id": made["id"]}


@router.post("/api/me/two-steps")
def turn_on_two_steps(body: two_steps.TurnOn, caller: SignedIn, session: Session):
    prove_self(caller, session, body.password)
    return two_steps.turn_on(caller, body)


class Current(BaseModel):
    password: str = ""


@router.post("/api/me/two-steps/off", status_code=204)
def turn_off_two_steps(body: Current, caller: SignedIn, session: Session):
    prove_self(caller, session, body.password)
    two_steps.turn_off(caller.db, caller.user_id)


@router.post("/api/me/addresses", status_code=204)
def add_own_address(body: Current, caller: SignedIn, session: Session, response: Response, proof: Held = None):
    """Adds what the proof is about: an email address, a phone or a Google account."""
    row = held_proof(caller.db, proof)
    if not row or (row["for_user"] != caller.user_id and row["kind"] != "google"):
        raise HTTPException(410, "That took too long. Please start again.")
    prove_self(caller, session, body.password)
    try:
        keep_address(caller.db, caller.user_id, row, replace=True)
    except UniqueViolation:
        raise HTTPException(409, f"Someone else in this shop uses this {LABELS[row['kind']]}") from None
    use_up(caller.db, row)
    response.delete_cookie("proof")


class Remove(Current):
    kind: Literal["email", "phone", "google"]


@router.post("/api/me/addresses/remove", status_code=204)
def remove_own_address(body: Remove, caller: SignedIn, session: Session):
    prove_self(caller, session, body.password)
    left = caller.db.execute(
        "UPDATE users SET " + {
            "email": "email = NULL, email_verified_at = NULL",
            "phone": "phone = NULL, phone_verified_at = NULL",
            "google": "google_sub = NULL, google_email = NULL",
        }[body.kind] + " WHERE id = %s RETURNING password_hash, email, phone, google_sub", (caller.user_id,)).fetchone()
    if not can_get_in(caller.db, left):
        raise HTTPException(409, "This is your only way to sign in. Set a password first.")


def can_get_in(db: Connection, person: dict) -> bool:
    ready = messages.ways(db)
    return bool(
        person["password_hash"] or (person["email"] and (ready["email"] or ready["google"]))
        or (person["phone"] and ready["phone"]) or (person.get("google_sub") and ready["google"]))
