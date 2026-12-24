"""Razorpay payment links: https://razorpay.com/docs/api/payments/payment-links/

The shop pays on Razorpay's own page, so no card or bank details ever reach us."""

import base64
import hashlib
import hmac
import json
import os
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from fastapi import HTTPException
from psycopg import Connection

from app import vault

API = os.environ.get("RAZORPAY_API", "https://api.razorpay.com/v1")


class RazorpayProblem(Exception):
    """Reaches the screens as 424. A 502 would look to them as if our own server were down."""


def call(keys: list[str], method: str, path: str, body: dict | None = None) -> dict:
    request = Request(f"{API}/{path}", method=method, headers={
        "Authorization": "Basic " + base64.b64encode(":".join(keys).encode()).decode(),
        "Content-Type": "application/json",
    }, data=json.dumps(body).encode() if body else None)
    try:
        with urlopen(request, timeout=10) as reply:
            return json.load(reply)
    except HTTPError as error:
        try:
            reason = json.load(error)["error"]["description"]
        except (ValueError, KeyError, TypeError):
            reason = f"error {error.code}"
        raise RazorpayProblem(reason) from None
    except (URLError, TimeoutError, ValueError) as error:
        raise RazorpayProblem(f"no answer from Razorpay ({type(error).__name__})") from None


def keys(db: Connection) -> list[str] | None:
    return vault.load(db, "razorpay.key_id", "razorpay.key_secret")


def start(held: list[str], id, amount: int, text: str, back_to: str | None = None) -> dict:
    back = {"callback_url": back_to, "callback_method": "get"} if back_to else {}
    return call(held, "POST", "payment_links", {
        "amount": amount, "currency": "INR", "reference_id": str(id), "description": text[:2000], **back})


def make_link(db: Connection, payment: dict, text: str, back_to: str) -> dict:
    held = keys(db)
    if not held:
        raise HTTPException(409, "Online payment is not set up yet. Please contact us to pay.")
    try:
        return start(held, payment["id"], payment["amount"], text, back_to)
    except RazorpayProblem as problem:
        raise HTTPException(424, f"Razorpay could not start the payment: {problem}") from None


def signed_by_razorpay(db: Connection, body: bytes, signature: str) -> bool:
    secret = vault.load(db, "razorpay.webhook_secret")
    if not secret:
        return False
    right = hmac.new(secret[0].encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(right.encode(), signature.encode())
