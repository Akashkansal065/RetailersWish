"""Sends e-invoices and e-way bills to the government's e-invoice system (IRP) through a GST
Suvidha Provider, by the published API: https://einv-apisandbox.nic.in

The provider's keys belong to the whole service and are set in the panel. Each shop has its
own API username and password, which it makes on the e-invoice portal.

This was written from the published format and has not met the real system yet. Try it with
a provider's sandbox before anything real.
"""

import base64
import json
import os
import re
from datetime import date
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from cryptography.hazmat.primitives import padding, serialization
from cryptography.hazmat.primitives.asymmetric import padding as rsa
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from fastapi import HTTPException
from psycopg import Connection

from app import vault
from app.core import Caller

SERVICE = ("gsp.address", "gsp.client_id", "gsp.client_secret", "gsp.public_key")


class Refused(Exception):
    """What the portal said, in its own words."""


def ready(db: Connection) -> bool:
    return db.execute(
        "SELECT count(*) = %s AS ok FROM service_keys WHERE name = ANY(%s)", (len(SERVICE), list(SERVICE))
    ).fetchone()["ok"]


def aes(key: bytes) -> Cipher:
    return Cipher(algorithms.AES256(key), modes.ECB())


def seal(key: bytes, plain: bytes) -> str:
    pad, cipher = padding.PKCS7(128).padder(), aes(key).encryptor()
    return base64.b64encode(cipher.update(pad.update(plain) + pad.finalize()) + cipher.finalize()).decode()


def open_up(key: bytes, sealed: str) -> bytes:
    pad, cipher = padding.PKCS7(128).unpadder(), aes(key).decryptor()
    return pad.update(cipher.update(base64.b64decode(sealed)) + cipher.finalize()) + pad.finalize()


def call(address: str, path: str, headers: dict, body: dict | None = None) -> dict:
    if not address.startswith(("https://", "http://127.0.0.1")):
        raise Refused("the provider's address must start with https://")
    request = Request(f"{address.rstrip('/')}/{path}", method="POST" if body else "GET",
                      headers={**headers, "Content-Type": "application/json"},
                      data=json.dumps(body).encode() if body else None)
    try:
        with urlopen(request, timeout=30) as reply:
            return json.load(reply)
    except HTTPError as error:
        raise Refused(f"error {error.code}") from None
    except (URLError, TimeoutError, ValueError) as error:
        raise Refused(f"no answer ({type(error).__name__})") from None


def problem(answer: dict) -> Refused:
    found = answer.get("ErrorDetails") or []
    return Refused("; ".join(str(one.get("ErrorMessage", "")) for one in found if isinstance(one, dict))[:400]
                   or "it gave no reason")


def login_names(caller: Caller, gstin: str | None) -> tuple[str, str]:
    main = caller.db.execute("SELECT gstin FROM businesses").fetchone()["gstin"]
    more = "" if gstin == main else f":{gstin}"
    return f"einvoice.username{more}", f"einvoice.password{more}"


def sign_in(caller: Caller, gstin: str | None) -> tuple[str, dict, bytes]:
    """The address, the headers for the next calls, and the key that seals them. Each GSTIN has its own login."""
    service = vault.load(caller.db, *SERVICE)
    if not service:
        raise HTTPException(409, "Sending straight to the government is not set up in this service yet")
    login = vault.load_shop(caller.db, caller.business_id, *login_names(caller, gstin))
    if not login or not gstin:
        raise HTTPException(409, "First enter the GSTIN, and the e-invoice login under Business, Connections")
    address, client_id, client_secret, public_key = service
    app_key = os.urandom(32)
    try:
        key = serialization.load_pem_public_key(public_key.encode())
    except ValueError:
        raise Refused("the government's public key in the panel is not a PEM key") from None
    secret = json.dumps({"UserName": login[0], "Password": login[1], "AppKey": base64.b64encode(app_key).decode(),
                         "ForceRefreshAccessToken": False}).encode()
    headers = {"client_id": client_id, "client_secret": client_secret, "Gstin": gstin}
    answer = call(address, "eivital/v1.04/auth", headers, {
        "Data": base64.b64encode(key.encrypt(base64.b64encode(secret), rsa.PKCS1v15())).decode()})
    if str(answer.get("Status")) != "1":
        raise problem(answer)
    data = answer["Data"]
    return address, {**headers, "user_name": login[0], "AuthToken": data["AuthToken"]}, open_up(app_key, data["Sek"])


def result(answer: dict, key: bytes) -> dict:
    if str(answer.get("Status")) != "1":
        raise problem(answer)
    return json.loads(open_up(key, answer["Data"]))


STATUS = {"ACT": "Active", "CNL": "Cancelled", "INA": "Not active", "PRO": "Provisional", "SUS": "Suspended"}


def look_up(caller: Caller, gstin: str) -> dict:
    """Who a GSTIN belongs to, as the government has it. Any of the shop's own logins will do."""
    ours = caller.db.execute("SELECT gstin FROM businesses").fetchone()["gstin"]
    address, headers, key = sign_in(caller, ours)
    found = result(call(address, f"eivital/v1.04/Master/gstin/{gstin}", headers), key)

    def text(name: str) -> str:
        return " ".join(str(found.get(name) or "").split())
    return {
        "name": (text("TradeName") or text("LegalName"))[:120], "legal_name": text("LegalName")[:120],
        "address": ", ".join(one for one in map(text, ("AddrBno", "AddrFlno", "AddrBnm", "AddrSt")) if one)[:500],
        "city": text("AddrLoc")[:50], "pincode": code if re.fullmatch(r"[1-9]\d{5}", code := text("AddrPncd")) else "",
        "status": STATUS.get(text("Status"), text("Status")), "active": text("Status") == "ACT",
        # A shop under the composition scheme charges no GST, so there is none to claim.
        "composition": text("TxpType") == "COM",
    }


def as_day(text: str) -> date:
    return date.fromisoformat(str(text)[:10])


def register(caller: Caller, invoice: dict) -> dict:
    """The number and the signed QR code of an e-invoice."""
    address, headers, key = sign_in(caller, invoice["SellerDtls"]["Gstin"])
    answer = call(address, "eicore/v1.03/Invoice", headers, {"Data": seal(key, json.dumps(invoice).encode())})
    already = next((
        one["Desc"]["Irn"] for one in answer.get("InfoDtls") or []
        if isinstance(one, dict) and one.get("InfCd") == "DUPIRN"
    ), None)
    if already:  # An earlier try did arrive, and only its answer was lost.
        answer = call(address, f"eicore/v1.03/Invoice/irn/{already}", headers)
    found = result(answer, key)
    return {"number": found["Irn"], "ack": str(found["AckNo"]), "day": as_day(found["AckDt"]),
            "qr": found["SignedQRCode"]}


def eway(caller: Caller, gstin: str, irn: str, trip: dict) -> dict:
    address, headers, key = sign_in(caller, gstin)
    found = result(call(address, "eiewb/v1.03/ewaybill", headers, {
        "Data": seal(key, json.dumps({"Irn": irn, **trip}).encode())}), key)
    till = found.get("EwbValidTill")
    return {"number": str(found["EwbNo"]), "ack": "", "day": as_day(till) if till else None, "qr": ""}
