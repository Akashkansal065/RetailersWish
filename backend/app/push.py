"""Alerts on the phones of people who asked for them, also while the app is closed (Web Push, RFC 8030).

A message goes through the push service of the phone's browser, such as Google's or Apple's. It is encrypted for
that one phone (RFC 8291), so the push service cannot read it. No account is needed: the server proves that it is
the same one that the phone agreed to with a key pair (RFC 8292), which comes from SECRETS_KEY.

What happened is written down in "alerts" together with the order or bill itself, and app/jobs.py, which waits
for that, sends it a moment later. So a slow push service never holds up a counter."""

import base64
import json
import os
import sys
import time
from typing import Annotated, Literal
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi import APIRouter, Cookie, HTTPException
from psycopg import Connection
from pydantic import BaseModel, Field, StringConstraints

from app import vault
from app.core import Caller, SignedIn, held_by
from app.items import LOW_STORES
from app.permissions import without_tabs
from app.security import token_hash

router = APIRouter()

Kind = Literal["order", "discount", "stock"]
NEEDS = {"order": "billing.online.view", "discount": "billing.bills.view", "stock": "stock.levels.view"}
# The address comes from the browser, and this server calls it. So it may only be a real push service.
HOSTS = ("fcm.googleapis.com", "push.services.mozilla.com", "push.apple.com", "notify.windows.com")
ORDER = int("ffffffff00000000ffffffffffffffffbce6faada7179e84f3b9cac2fc632551", 16)  # of the curve P-256


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def point(key: ec.EllipticCurvePublicKey) -> bytes:
    return key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)


def derive(secret: bytes, salt: bytes | None, info: bytes, length: int) -> bytes:
    return HKDF(hashes.SHA256(), length, salt, info).derive(secret)


def own_keys() -> dict[str, ec.EllipticCurvePrivateKey]:
    """By the public half, the newest first. An older SECRETS_KEY still reaches the phones that agreed to it."""
    if not vault.ready():
        return {}
    found = {}
    for secret in os.environ["SECRETS_KEY"].split(","):
        if secret.strip():
            number = int.from_bytes(derive(bytes.fromhex(secret.strip()), None, b"web push", 48)) % (ORDER - 1) + 1
            private = ec.derive_private_key(number, ec.SECP256R1())
            found[b64(point(private.public_key()))] = private
    return found


def encrypted(text: bytes, p256dh: str, auth: str, private: ec.EllipticCurvePrivateKey | None = None, salt: bytes | None = None) -> bytes:
    private, salt = private or ec.generate_private_key(ec.SECP256R1()), salt or os.urandom(16)
    theirs, mine = unb64(p256dh), point(private.public_key())
    shared = private.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), theirs))
    secret = derive(shared, unb64(auth), b"WebPush: info\0" + theirs + mine, 32)
    key = derive(secret, salt, b"Content-Encoding: aes128gcm\0", 16)
    nonce = derive(secret, salt, b"Content-Encoding: nonce\0", 12)
    return salt + (4096).to_bytes(4) + bytes([len(mine)]) + mine + AESGCM(key).encrypt(nonce, text + b"\x02", None)


def proof(endpoint: str, public: str, private: ec.EllipticCurvePrivateKey) -> str:
    """Says which server this is, to this push service, for half a day."""
    parts = urlsplit(endpoint)
    told = {"aud": f"{parts.scheme}://{parts.netloc}", "exp": int(time.time()) + 12 * 3600, "sub": os.environ.get("PUBLIC_URL") or "https://localhost"}
    text = f"{b64(b'{\"typ\":\"JWT\",\"alg\":\"ES256\"}')}.{b64(json.dumps(told).encode())}"
    r, s = decode_dss_signature(private.sign(text.encode(), ec.ECDSA(hashes.SHA256())))
    return f"vapid t={text}.{b64(r.to_bytes(32) + s.to_bytes(32))}, k={public}"


class Gone(Exception):
    """The phone does not want them any more."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def deliver(device: dict, message: dict) -> None:
    keys = own_keys()
    if device["server_key"] not in keys:
        raise Gone
    request = Request(device["endpoint"], method="POST", data=encrypted(json.dumps(message).encode(), device["p256dh"], device["auth"]), headers={
        "Authorization": proof(device["endpoint"], device["server_key"], keys[device["server_key"]]),
        "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream", "TTL": "14400", "Urgency": "high"})
    try:
        with build_opener(NoRedirect).open(request, timeout=10):
            pass
    except HTTPError as error:
        if error.code in (403, 404, 410):
            raise Gone from None
        raise


def real_push_service(endpoint: str) -> bool:
    parts = urlsplit(endpoint)
    host = parts.hostname or ""
    return parts.scheme == "https" and parts.port in (None, 443) and "@" not in parts.netloc and any(
        host == one or host.endswith("." + one) for one in HOSTS)


# ---- Asking for them ----


@router.get("/api/me/alerts")
def my_alerts(caller: SignedIn):
    """The key that a browser needs to agree, and what this person may be told."""
    return {"key": next(iter(own_keys()), None), "kinds": [kind for kind, need in NEEDS.items() if caller.can(need)]}


Bytes = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]+$", max_length=100)]


class Phone(BaseModel):
    endpoint: Annotated[str, StringConstraints(max_length=1000)]
    p256dh: Bytes
    auth: Bytes
    server_key: Bytes
    kinds: Annotated[list[Kind], Field(min_length=1, max_length=len(NEEDS))]


@router.post("/api/me/alerts", status_code=204)
def turn_on(body: Phone, caller: SignedIn, session: Annotated[str | None, Cookie()] = None):
    """This belongs to the sign-in on that phone, and ends with it."""
    if not real_push_service(body.endpoint):
        raise HTTPException(422, "This browser's push service is not known here")
    try:
        encrypted(b"", body.p256dh, body.auth)
    except ValueError:
        raise HTTPException(422, "The keys of the browser are not right") from None
    if body.server_key not in own_keys():
        raise HTTPException(409, "Turn alerts off and on again")
    # The browser may have been somebody else's before. Its address is a secret that only this browser knows.
    caller.db.execute("SELECT forget_push_device(%s)", (body.endpoint,))
    caller.db.execute(
        "INSERT INTO push_devices (endpoint, business_id, session_id, p256dh, auth, server_key, kinds) "
        "SELECT %s, business_id, id, %s, %s, %s, %s FROM sessions WHERE token_hash = %s",
        (body.endpoint, body.p256dh, body.auth, body.server_key, sorted(set(body.kinds)), token_hash(session or "")))


class Endpoint(BaseModel):
    endpoint: Annotated[str, StringConstraints(max_length=1000)]


@router.post("/api/me/alerts/off", status_code=204)
def turn_off(body: Endpoint, caller: SignedIn):
    caller.db.execute("DELETE FROM push_devices WHERE endpoint = %s", (body.endpoint,))


@router.post("/api/me/alerts/test", status_code=204)
def try_out(body: Endpoint, caller: SignedIn):
    device = caller.db.execute("SELECT * FROM push_devices WHERE endpoint = %s", (body.endpoint,)).fetchone()
    if not device:
        raise HTTPException(404, "Turn alerts on first")
    try:
        deliver(device, {"title": "Alerts work on this phone", "body": "You will hear about what you chose.", "page": "account"})
    except Gone:
        raise HTTPException(409, "The phone does not take alerts any more. Turn them off and on again.") from None
    except (HTTPError, URLError, TimeoutError, OSError):
        raise HTTPException(502, "The push service did not answer. Try again later.") from None


# ---- What happened ----


def tell(db: Connection, business: UUID, store: UUID | None, kind: Kind, title: str, body: str, page: str) -> None:
    """Written down only when somebody wants to hear it."""
    db.execute(
        "INSERT INTO alerts (business_id, store_id, kind, title, body, page) SELECT %(b)s, %(s)s, %(k)s, %(t)s, %(x)s, %(p)s "
        "WHERE EXISTS (SELECT FROM push_devices WHERE business_id = %(b)s AND %(k)s = ANY (kinds))",
        {"b": business, "s": store, "k": kind, "t": title, "x": body[:300], "p": page})


def low_stock(caller: Caller) -> int:
    """Items that fell to their warning level since the last look, all in one alert."""
    if not caller.db.execute("SELECT 1 FROM push_devices WHERE 'stock' = ANY (kinds)").fetchone():
        return 0
    low = {row["id"]: row["name"] for row in caller.db.execute(
        "SELECT id, name FROM (SELECT i.id, i.name, i.low_stock AS level, "
        "    coalesce((SELECT sum(m.qty) FROM stock_totals m WHERE m.item_id = i.id), 0) AS qty, "
        f"   {LOW_STORES} AS stores FROM items i WHERE i.active AND NOT i.is_service) x "
        "WHERE (level > 0 AND qty <= level) OR stores <> '{}' ORDER BY name")}
    told = {row["item_id"] for row in caller.db.execute("SELECT item_id FROM low_told")}
    caller.db.execute("DELETE FROM low_told WHERE NOT item_id = ANY(%s)", (list(low),))
    names = [name for item, name in low.items() if item not in told]
    if not names:
        return 0
    caller.db.cursor().executemany(
        "INSERT INTO low_told (business_id, item_id) VALUES (%s, %s)", [(caller.business_id, item) for item in low if item not in told])
    more = f" and {len(names) - 5} more" if len(names) > 5 else ""
    tell(caller.db, caller.business_id, None, "stock", f"{len(names)} {'item is' if len(names) == 1 else 'items are'} running low",
         ", ".join(names[:5]) + more, "stock?low")
    return 1


def send_waiting(db: Connection) -> int:
    """Everything written down in the last hours, for app/jobs.py, which sees every shop."""
    sent = 0
    with db.transaction():
        waiting = db.execute("DELETE FROM alerts RETURNING *, at > now() - interval '4 hours' AS fresh").fetchall()
        for alert in waiting if own_keys() else []:
            devices = db.execute(
                "SELECT d.*, u.store_id, r.is_owner, r.permissions, x.left_out FROM push_devices d JOIN sessions s ON s.id = d.session_id "
                "JOIN users u ON u.id = s.user_id JOIN roles r ON r.id = u.role_id JOIN subscription_rights x ON x.business_id = d.business_id "
                "WHERE d.business_id = %s AND %s = ANY (d.kinds) AND s.expires_at > now() AND u.active", (alert["business_id"], alert["kind"])).fetchall()
            for one in devices if alert["fresh"] else []:
                if NEEDS[alert["kind"]] not in without_tabs(held_by(one), one["left_out"]):
                    continue
                if one["store_id"] and one["store_id"] != alert["store_id"]:
                    continue
                try:
                    deliver(one, {"title": alert["title"], "body": alert["body"], "page": alert["page"]})
                    sent += 1
                except Gone:
                    db.execute("DELETE FROM push_devices WHERE endpoint = %s", (one["endpoint"],))
                except (HTTPError, URLError, TimeoutError, OSError) as error:
                    print(f"ALERT NOT SENT: {type(error).__name__} {getattr(error, 'code', '')}", file=sys.stderr)
    return sent
