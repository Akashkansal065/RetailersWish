"""Sends messages through WhatsApp's Cloud API, from the shop's own business number.

A shop may only start a conversation with a template that Meta has approved. The shop
registers the texts below on Meta's site and gives us their names.
https://developers.facebook.com/docs/whatsapp/cloud-api/guides/send-message-templates
"""

import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from app import vault
from app.core import Caller
from app.fields import indian_mobile

API = os.environ.get("WHATSAPP_API", "https://graph.facebook.com/v23.0")

TEXTS = {
    "bill": "Dear {{1}}, thank you for shopping at {{2}}. Your bill of {{3}} is here: {{4}} Have a good day.",
    "due": "Dear {{1}}, {{2}} is overdue at {{3}}. Please pay when you can. Thank you.",
    "statement": "Dear {{1}}, your account at {{2}} stands at {{3}}. See every bill and payment here: {{4}} Thank you.",
    "refill": "Dear {{1}}, your medicine may run out on {{2}}. {{3}} has it ready for you. Call us to order.",
}


class NotSent(Exception):
    """Says in plain words why. Never contains a key."""


def keys(caller: Caller) -> list[str] | None:
    return vault.load_shop(caller.db, caller.business_id, "whatsapp.phone_id", "whatsapp.token")


def call(held: list[str], path: str, body: dict | None = None) -> dict:
    request = Request(f"{API}/{quote(held[0])}{path}", method="POST" if body else "GET", headers={
        "Authorization": f"Bearer {held[1]}", "Content-Type": "application/json",
    }, data=json.dumps(body).encode() if body else None)
    try:
        with urlopen(request, timeout=10) as reply:
            return json.load(reply)
    except HTTPError as error:
        try:
            reason = json.load(error)["error"]["message"]
        except (ValueError, KeyError, TypeError):
            reason = f"error {error.code}"
        raise NotSent(str(reason)[:200]) from None
    except (URLError, TimeoutError, ValueError) as error:
        raise NotSent(f"no answer from WhatsApp ({type(error).__name__})") from None


def number_of(held: list[str]) -> str:
    found = call(held, "?fields=display_phone_number,verified_name")
    return f"{found.get('verified_name', '')} {found.get('display_phone_number', '')}".strip()


def send(held: list[str], to: str, template: str, language: str, *values: str) -> None:
    try:
        phone = indian_mobile(to).lstrip("+")
    except ValueError as problem:
        raise NotSent(str(problem)) from None
    call(held, "/messages", {
        "messaging_product": "whatsapp", "to": phone, "type": "template",
        "template": {"name": template, "language": {"code": language}, "components": [{
            "type": "body",
            # WhatsApp refuses line breaks and long gaps inside a value.
            "parameters": [{"type": "text", "text": " ".join(value.split()) or "-"} for value in values],
        }]},
    })
