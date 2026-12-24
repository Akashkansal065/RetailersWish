"""Sends codes by email and SMS, and talks to Google. The keys are set in the service's panel.

Email goes through any provider's SMTP server. SMS goes through MSG91, because India's
rules (TRAI, DLT) allow only registered senders with registered texts: the text itself is
the template that MSG91 holds, and we only send the code for it.
"""

import json
import os
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid, parseaddr
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from psycopg import Connection

from app import vault

MSG91 = os.environ.get("MSG91_API", "https://control.msg91.com/api/v5")
GOOGLE_TOKEN = os.environ.get("GOOGLE_TOKEN_URL", "https://oauth2.googleapis.com/token")
CODE_MINUTES = 10

EMAIL_KEYS = ("smtp.host", "smtp.port", "smtp.username", "smtp.password", "smtp.from")
SMS_KEYS = ("msg91.auth_key", "msg91.template_id")
GOOGLE_KEYS = ("google.client_id", "google.client_secret")


class NotSent(Exception):
    """Says in plain words why an outside service did not do it. Never contains a key."""


def ways(db: Connection) -> dict[str, bool]:
    """Which ways of signing in the service has set up. A password always works."""
    held = {row["name"] for row in db.execute("SELECT name FROM service_keys")}
    return {"email": held.issuperset(EMAIL_KEYS), "phone": held.issuperset(SMS_KEYS),
            "google": held.issuperset(GOOGLE_KEYS)}


def keys_for(db: Connection, kind: str) -> list[str] | None:
    return vault.load(db, *{"email": EMAIL_KEYS, "phone": SMS_KEYS, "google": GOOGLE_KEYS}[kind])


def send_code(kind: str, keys: list[str], to: str, code: str) -> None:
    if kind == "phone":
        return send_sms(keys, to, code)
    send_email(
        keys, to, f"{code} is your RetailersWish code",
        f"Your RetailersWish code is {code}\n\n"
        f"It works for {CODE_MINUTES} minutes. Do not give it to anyone, and not to our support "
        "either: we never ask for it.\n\n"
        "If you did not ask for a code, you can ignore this email. Nobody can sign in without the code.\n",
    )


def send_email(keys: list[str], to: str, subject: str, text: str) -> None:
    host, port, username, password, sender = keys
    message = EmailMessage()
    try:
        message["From"], message["To"], message["Subject"] = sender, to, subject
        message["Date"] = formatdate()
        message["Message-ID"] = make_msgid(domain=parseaddr(sender)[1].rpartition("@")[2] or None)
        message.set_content(text)
        secure = ssl.create_default_context()
        # Port 465 is encrypted from the start. Others have to switch to it before the password goes out.
        if int(port) == 465:
            server = smtplib.SMTP_SSL(host, 465, timeout=15, context=secure)
        else:
            server = smtplib.SMTP(host, int(port), timeout=15)
        with server:
            if int(port) != 465:
                server.starttls(context=secure)
            server.login(username, password)
            server.send_message(message)
    except smtplib.SMTPAuthenticationError:
        raise NotSent("the mail server did not accept the username or password") from None
    except smtplib.SMTPRecipientsRefused:
        raise NotSent("the mail server did not accept this address") from None
    except (smtplib.SMTPException, OSError, ValueError) as error:
        raise NotSent(f"the mail server could not be used ({type(error).__name__})") from None


def ask(request: Request) -> tuple[int, dict]:
    try:
        with urlopen(request, timeout=10) as reply:
            return reply.status, json.load(reply)
    except HTTPError as error:
        try:
            return error.code, json.load(error)
        except ValueError:
            return error.code, {}
    except (URLError, TimeoutError, ValueError) as error:
        raise NotSent(f"no answer ({type(error).__name__})") from None


def send_sms(keys: list[str], to: str, code: str) -> None:
    auth_key, template = keys
    query = urlencode({"template_id": template, "mobile": to.lstrip("+"), "otp": code, "otp_expiry": CODE_MINUTES})
    status, answer = ask(Request(f"{MSG91}/otp?{query}", method="POST", data=b"{}", headers={
        "authkey": auth_key, "Content-Type": "application/json"}))
    # MSG91 also answers 200 when it refuses, and then says so in "type".
    if status != 200 or not isinstance(answer, dict) or answer.get("type") != "success":
        reason = answer.get("message") if isinstance(answer, dict) else None
        raise NotSent(f"MSG91 says: {str(reason or f'error {status}')[:200]}")


def google_tokens(keys: list[str], **fields: str) -> tuple[int, dict]:
    client_id, client_secret = keys
    body = urlencode({
        "client_id": client_id, "client_secret": client_secret, "grant_type": "authorization_code", **fields})
    return ask(Request(GOOGLE_TOKEN, method="POST", data=body.encode()))
