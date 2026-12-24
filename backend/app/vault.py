"""Encrypts the keys of outside services before they reach the database.

SECRETS_KEY is 64 hex digits, made with "openssl rand -hex 32". It is never stored in
the database, so a stolen backup does not give the keys away. To change it, put the
new one in front of the old one with a comma between, run "python -m app.admin
change-secrets-key", and then take the old one out.
"""

import hashlib
import hmac
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from psycopg import Connection


class NoSecretsKey(RuntimeError):
    pass


def _ciphers() -> list[AESGCM]:
    try:
        keys = [bytes.fromhex(one) for one in os.environ.get("SECRETS_KEY", "").split(",") if one.strip()]
        if keys and all(len(key) == 32 for key in keys):
            return [AESGCM(key) for key in keys]
    except ValueError:
        pass
    raise NoSecretsKey("SECRETS_KEY on the server must be 64 hex digits")


def ready() -> bool:
    try:
        return bool(_ciphers())
    except NoSecretsKey:
        return False


def encrypt(name: str, value: str) -> bytes:
    """The name is sealed in too, so one key's value cannot be passed off as another's."""
    nonce = os.urandom(12)
    return nonce + _ciphers()[0].encrypt(nonce, value.encode(), name.encode())


def decrypt(name: str, sealed: bytes) -> str:
    for cipher in _ciphers():
        try:
            return cipher.decrypt(sealed[:12], sealed[12:], name.encode()).decode()
        except InvalidTag:
            continue
    raise NoSecretsKey("SECRETS_KEY on the server is not the one that encrypted this key")


def mac(text: str) -> bytes:
    """Proves a short code without storing it. A plain hash of six digits is guessed at once."""
    first = os.environ.get("SECRETS_KEY", "").split(",")[0].strip()
    _ciphers()
    return hmac.new(bytes.fromhex(first), b"code:" + text.encode(), hashlib.sha256).digest()


# Every key that the service can keep. A new provider only needs its lines here.
KEYS = {
    "razorpay": {
        "label": "Razorpay",
        "about": "Takes subscription payments from shops.",
        "keys": {
            "razorpay.key_id": "Key ID",
            "razorpay.key_secret": "Key secret",
            "razorpay.webhook_secret": "Webhook secret",
        },
    },
    "email": {
        "label": "Email",
        "about": "Sends codes for signing in. Any provider with SMTP works, such as Zoho Mail, Google "
                 "Workspace or Amazon SES.",
        "keys": {
            "smtp.host": "Server",
            "smtp.port": "Port",
            "smtp.username": "Username",
            "smtp.password": "Password",
            "smtp.from": "Sender's address",
        },
    },
    "sms": {
        "label": "SMS (MSG91)",
        "about": "Sends codes to Indian mobile numbers. India's DLT rules need your business, your sender "
                 "name and the text of the message to be registered first.",
        "keys": {
            "msg91.auth_key": "Auth key",
            "msg91.template_id": "OTP template ID",
        },
    },
    "google": {
        "label": "Google sign-in",
        "about": "Shows a \"Continue with Google\" button to the shops.",
        "keys": {
            "google.client_id": "Client ID",
            "google.client_secret": "Client secret",
        },
    },
    "gsp": {
        "label": "GST provider (GSP)",
        "about": "For sending e-invoices and e-way bills straight to the government. "
                 "Nothing uses these yet: that starts once a provider is chosen.",
        "keys": {
            "gsp.name": "Provider's name",
            "gsp.address": "API address",
            "gsp.client_id": "Client ID",
            "gsp.client_secret": "Client secret",
        },
    },
}
NAMES = frozenset(name for group in KEYS.values() for name in group["keys"])

# Not secret, so the panel may show them in full.
PUBLIC = frozenset({
    "razorpay.key_id", "smtp.host", "smtp.port", "smtp.username", "smtp.from", "msg91.template_id",
    "google.client_id",
})


def load(db: Connection, *names: str) -> list[str] | None:
    """These keys in plain text, or None when one is missing."""
    assert NAMES.issuperset(names)
    sealed = {row["name"]: row["value"] for row in db.execute(
        "SELECT name, value FROM service_keys WHERE name = ANY(%s)", (list(names),)
    )}
    return [decrypt(name, sealed[name]) for name in names] if len(sealed) == len(names) else None
