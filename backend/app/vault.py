"""Encrypts the keys of outside services before they reach the database.

SECRETS_KEY is 64 hex digits, made with "openssl rand -hex 32". It is never stored in
the database, so a stolen backup does not give the keys away. To change it, put the
new one in front of the old one with a comma between, run "python -m app.admin
change-secrets-key", and then take the old one out.
"""

import hashlib
import hmac
import os
from uuid import UUID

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
    "assistant": {
        "label": "Assistant (Claude by Anthropic)",
        "about": "Reads photos of supplier bills and answers questions about a shop. Anthropic charges you for use. "
                 "Each shop's owner has to turn it on.",
        "keys": {"anthropic.api_key": "API key"},
    },
    "gsp": {
        "label": "GST provider (GSP)",
        "about": "For sending e-invoices and e-way bills straight to the government. "
                 "Each shop then enters its own e-invoice login. Try it with the provider's sandbox first.",
        "keys": {
            "gsp.name": "Provider's name",
            "gsp.address": "API address",
            "gsp.client_id": "Client ID",
            "gsp.client_secret": "Client secret",
            "gsp.public_key": "The government's public key (PEM)",
        },
    },
    "gst": {
        "label": "GST returns (GSP)",
        "about": "Fetches GSTR-2B for the shops, after a code from the portal. The addresses hold the provider's version "
                 "numbers, such as https://gsp.example/taxpayerapi/v1.0 and https://gsp.example/taxpayerapi/v4.1/returns. "
                 "Try it with the provider's sandbox first.",
        "keys": {
            "gst.sign_in_address": "Address for signing in",
            "gst.returns_address": "Address for returns",
            "gst.client_id": "Client ID",
            "gst.client_secret": "Client secret",
            "gst.public_key": "The GST portal's public key or certificate (PEM)",
        },
    },
}
# The keys of a shop's own accounts. The shop sets these itself.
SHOP_KEYS = {
    "razorpay": {
        "label": "Razorpay",
        "about": "Your customers pay by UPI or card, and the counter and the online page see that the money came.",
        "keys": {"razorpay.key_id": "Key ID", "razorpay.key_secret": "Key secret"},
    },
    "whatsapp": {
        "label": "WhatsApp Business",
        "about": "Sends bills and reminders by itself, from your own business number. Meta charges you for messages.",
        "keys": {"whatsapp.phone_id": "Phone number ID", "whatsapp.token": "Permanent access token"},
    },
    "einvoice": {
        "label": "E-invoice login",
        "about": "The API username and password that you make on the e-invoice portal, for sending without a file.",
        "keys": {"einvoice.username": "Username", "einvoice.password": "Password"},
    },
}
SHOP_NAMES = frozenset(name for group in SHOP_KEYS.values() for name in group["keys"])
SHOP_PUBLIC = frozenset({"razorpay.key_id", "whatsapp.phone_id", "einvoice.username"})
NAMES = frozenset(name for group in KEYS.values() for name in group["keys"])

# Not secret, so the panel may show them in full.
PUBLIC = frozenset({
    "razorpay.key_id", "smtp.host", "smtp.port", "smtp.username", "smtp.from", "msg91.template_id",
    "google.client_id", "gst.sign_in_address", "gst.returns_address",
})


def load(db: Connection, *names: str) -> list[str] | None:
    """These keys in plain text, or None when one is missing."""
    assert NAMES.issuperset(names)
    sealed = {row["name"]: row["value"] for row in db.execute(
        "SELECT name, value FROM service_keys WHERE name = ANY(%s)", (list(names),)
    )}
    return [decrypt(name, sealed[name]) for name in names] if len(sealed) == len(names) else None


def of_shop(business: UUID, name: str) -> str:
    """Sealed in with the key, so that one shop's key cannot be passed off as another's."""
    return f"shop:{business}:{name}"


def load_shop(db: Connection, business: UUID, *names: str) -> list[str] | None:
    """These keys of the shop in plain text, or None when one is missing."""
    assert SHOP_NAMES.issuperset(name.partition(":")[0] for name in names)  # a login of one GSTIN has it behind a colon
    sealed = {row["name"]: row["value"] for row in db.execute(
        "SELECT name, value FROM shop_keys WHERE business_id = %s AND name = ANY(%s)", (business, list(names)),
    )}
    return [decrypt(of_shop(business, name), sealed[name]) for name in names] if len(sealed) == len(names) else None
