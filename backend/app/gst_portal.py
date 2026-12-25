"""Fetches GSTR-2B from the GST portal through a GST Suvidha Provider, so that nobody has to download
and add a file. The portal sends a code to the phone that is registered there, and then the
connection stays open for a few hours. Nothing is ever filed or changed on the portal.

The provider's addresses and keys belong to the whole service and are set in the panel, with the
version numbers in the addresses, because they change. This was written from public descriptions
and has not met the real system yet. Try it with a provider's sandbox before anything real.
"""

import base64
import hashlib
import hmac
import json
import os
import re
from datetime import UTC, date, datetime, timedelta
from typing import Annotated
from urllib.parse import urlencode
from uuid import uuid4

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import padding as rsa
from fastapi import APIRouter, HTTPException, Request
from psycopg import Connection
from pydantic import BaseModel, Field, StringConstraints

from app import vault
from app.core import Caller, lock, needs, today
from app.faults import visitor
from app.fields import Gstin
from app.gstn import Refused, call, open_up, seal
from app.gstr2b import save_file
from app.registrations import registrations

router = APIRouter()

See = Annotated[Caller, needs("purchases.gst.view")]
Edit = Annotated[Caller, needs("purchases.gst.edit")]

SERVICE = ("gst.sign_in_address", "gst.returns_address", "gst.client_id", "gst.client_secret", "gst.public_key")
LONGEST = 360  # minutes that the portal keeps a session open
MOST_FILES = 100
# What the portal answers, and what a person can do about it.
SIGN_IN_AGAIN = {"RETOTPREQUEST", "EVCREQUEST", "AUTH4033", "AUTH4038", "AUTH158", "RET2B1010", "TEC4002"}
MEANINGS = {
    "AUTH4034": "The code is wrong",
    "AUTH4032": "The portal does not know this username",
    "AUTH4037": "The portal does not let software in yet. On the GST portal open My Profile, Manage API Access, and allow it",
    "AUTH002": "The portal does not let software in yet. On the GST portal open My Profile, Manage API Access, and allow it",
    "GTR2B-002": "The portal has not made the list of this month yet. It is ready on the 14th of the next month",
    "RET2B1018": "The portal has not made the list of this month yet. It is ready on the 14th of the next month",
    "RET2B1023": "The portal is still making the list, or it is empty. Try again later",
    "RET2B1016": "The portal has nothing for this month",
    "GTR2B-001": "There is no list for this month. With quarterly returns it comes once in a quarter",
}


def ready(db: Connection) -> bool:
    return db.execute(
        "SELECT count(*) = %s AS ok FROM service_keys WHERE name = ANY(%s)", (len(SERVICE), list(SERVICE))).fetchone()["ok"]


class Ended(Refused):
    """The portal wants a new code."""


def answer_of(answer: dict) -> dict:
    if str(answer.get("status_cd")) == "1":
        return answer
    error = answer.get("error") or {}
    code = str(error.get("error_cd") or error.get("errorCodes") or "")
    text = MEANINGS.get(code) or str(error.get("message") or "it gave no reason")[:300]
    raise (Ended if code in SIGN_IN_AGAIN else Refused)(text)


def public_key(pem: str):
    try:
        if "CERTIFICATE" in pem:
            return x509.load_pem_x509_certificate(pem.encode()).public_key()
        return serialization.load_pem_public_key(pem.encode())
    except ValueError:
        raise Refused("the GST portal's public key in the panel is not a PEM key") from None


def service(caller: Caller) -> dict:
    found = vault.load(caller.db, *SERVICE)
    if not found:
        raise HTTPException(409, "Fetching from the GST portal is not set up in this service yet")
    return dict(zip(SERVICE, found, strict=True))


def headers(keys: dict, request: Request, gstin: str, username: str) -> dict:
    return {"clientid": keys["gst.client_id"], "client-secret": keys["gst.client_secret"], "state-cd": gstin[:2], "gstin": gstin,
            "username": username, "ip-usr": visitor(request)[0], "txn": uuid4().hex}


def label(caller: Caller, gstin: str, part: str) -> str:
    return vault.of_shop(caller.business_id, f"portal.{part}:{gstin}")


def one_gstin(caller: Caller, gstin: str) -> str:
    if gstin not in [one["gstin"] for one in registrations(caller)]:
        raise HTTPException(404, "The business does not have this GSTIN")
    return gstin


def session(caller: Caller, gstin: str) -> dict:
    lock(caller, f"portal:{gstin}")
    found = caller.db.execute("SELECT * FROM portal_sessions WHERE gstin = %s", (gstin,)).fetchone()
    if not found:
        raise HTTPException(409, "First ask the portal for a code")
    return found


@router.get("/api/gst-portal")
def portal(caller: See, gstin: str = ""):
    """Whether the list can be fetched, and until when the connection is open."""
    found = caller.db.execute("SELECT username, ends_at FROM portal_sessions WHERE gstin = %s", (gstin,)).fetchone()
    return {"ready": ready(caller.db), "username": found["username"] if found else "",
            "open_until": found["ends_at"] if found and found["ends_at"] and found["ends_at"] > datetime.now(UTC) else None}


class AskCode(BaseModel):
    gstin: Gstin
    username: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9._@-]{3,80}$")]


@router.post("/api/gst-portal/code", status_code=204)
def ask_code(body: AskCode, caller: Edit, request: Request):
    """The portal sends a code to the phone and email that are registered there."""
    one_gstin(caller, body.gstin)
    keys, app_key = service(caller), os.urandom(32)
    try:
        answer_of(call(keys["gst.sign_in_address"], "authenticate", headers(keys, request, body.gstin, body.username), {
            "action": "OTPREQUEST", "username": body.username,
            "app_key": base64.b64encode(public_key(keys["gst.public_key"]).encrypt(app_key, rsa.PKCS1v15())).decode()}))
    except Refused as problem:
        raise HTTPException(424, f"The GST portal did not send a code: {problem}") from None
    caller.db.execute(
        "INSERT INTO portal_sessions (business_id, gstin, username, app_key) VALUES (%s, %s, %s, %s) "
        "ON CONFLICT (business_id, gstin) DO UPDATE SET username = excluded.username, app_key = excluded.app_key, "
        "  token = NULL, session_key = NULL, ends_at = NULL",
        (caller.business_id, body.gstin, body.username,
         vault.encrypt(label(caller, body.gstin, "app_key"), base64.b64encode(app_key).decode())))


class EnterCode(BaseModel):
    gstin: Gstin
    code: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9]{4,8}$")]


@router.post("/api/gst-portal/sign-in", status_code=204)
def enter_code(body: EnterCode, caller: Edit, request: Request):
    keys, now = service(caller), session(caller, body.gstin)
    app_key = base64.b64decode(vault.decrypt(label(caller, body.gstin, "app_key"), now["app_key"]))
    try:
        found = answer_of(call(keys["gst.sign_in_address"], "authenticate", headers(keys, request, body.gstin, now["username"]), {
            "action": "AUTHTOKEN", "username": now["username"], "otp": seal(app_key, body.code.encode()),
            "app_key": base64.b64encode(public_key(keys["gst.public_key"]).encrypt(app_key, rsa.PKCS1v15())).decode()}))
        key = open_up(app_key, found["sek"])
    except Refused as problem:
        raise HTTPException(424, f"The GST portal did not accept it: {problem}") from None
    except (KeyError, ValueError):
        raise HTTPException(424, "The GST portal gave an answer that could not be read. Ask for a new code.") from None
    try:
        minutes = min(int(found.get("expiry") or LONGEST), LONGEST)
    except ValueError:
        minutes = LONGEST
    caller.db.execute(
        "UPDATE portal_sessions SET token = %s, session_key = %s, ends_at = %s WHERE gstin = %s",
        (vault.encrypt(label(caller, body.gstin, "token"), found["auth_token"]),
         vault.encrypt(label(caller, body.gstin, "session_key"), base64.b64encode(key).decode()),
         datetime.now(UTC) + timedelta(minutes=minutes), body.gstin))


def unwrap(answer: dict, session_key: bytes) -> dict:
    """The answer has a key of its own, which the key of the session opens."""
    try:
        key = open_up(session_key, answer["rek"])
        text = open_up(key, answer["data"])
        if answer.get("hmac") and not hmac.compare_digest(
                base64.b64encode(hmac.digest(key, text, hashlib.sha256)).decode(), str(answer["hmac"])):
            raise Refused("the answer was changed on its way")
        return json.loads(base64.b64decode(text))
    except (KeyError, ValueError):
        raise Refused("the answer could not be read") from None


class Fetch(BaseModel):
    gstin: Gstin
    month: Annotated[str, Field(pattern=r"^20[0-9]{2}-(0[1-9]|1[0-2])$")]


@router.post("/api/gst-portal/fetch", status_code=201)
def fetch(body: Fetch, caller: Edit, request: Request):
    """Take over the list of one month, as if its file was added by hand."""
    first = date.fromisoformat(f"{body.month}-01")
    if first >= today().replace(day=1):
        raise HTTPException(422, "The list of a month is ready on the 14th of the next month")
    keys, now = service(caller), session(caller, one_gstin(caller, body.gstin))
    if not now["ends_at"] or now["ends_at"] <= datetime.now(UTC):
        raise HTTPException(409, "The connection to the GST portal has ended. Ask for a new code.")
    session_key = base64.b64decode(vault.decrypt(label(caller, body.gstin, "session_key"), now["session_key"]))
    more = {"auth-token": vault.decrypt(label(caller, body.gstin, "token"), now["token"])}

    def part(number: int | None) -> dict:
        query = urlencode({"action": "GET2B", "gstin": body.gstin, "rtnprd": f"{first:%m%Y}"} | ({"file_num": number} if number else {}))
        found = unwrap(answer_of(call(
            keys["gst.returns_address"], f"gstr2b?{query}", headers(keys, request, body.gstin, now["username"]) | more)), session_key)
        return found.get("data") if isinstance(found.get("data"), dict) else found

    try:
        whole = part(None)
        # A long list comes in several files. What stands in two of them counts once.
        files = int(whole["fc"]) if re.fullmatch(r"[0-9]{1,4}", str(whole.get("fc") or "")) else 0
        if files > MOST_FILES:
            raise Refused("the list is too long. Download it from the portal")
        parts = [part(number) for number in range(1, files + 1)] if files > 1 or "docdata" not in whole and files else [whole]
    except Ended:
        raise HTTPException(409, "The connection to the GST portal has ended. Ask for a new code.") from None
    except Refused as problem:
        raise HTTPException(424, f"The GST portal did not give the list: {problem}") from None
    saved = [save_file(caller, json.dumps(one).encode(), add=place > 0) for place, one in enumerate(parts)]
    return saved[0] | {"documents": sum(one["documents"] for one in saved)}
