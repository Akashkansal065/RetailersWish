"""Fetching GSTR-2B and looking up a GSTIN, against stand-ins that really open what was sealed."""

import base64
import hashlib
import hmac
import json
import os
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from test_connections import connect
from test_gst_match import GUPTA, SHOP, file, invoice

from app import gst_portal, gstn, vault
from app.core import today

PRIVATE = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PUBLIC = PRIVATE.public_key().public_bytes(
    serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
DAY = today().replace(day=1) - timedelta(days=5)
MONTH = f"{DAY:%Y-%m}"


@pytest.fixture
def keys(admin):
    names = {
        "gst.sign_in_address": "https://gsp.example.com/taxpayerapi/v1.0", "gst.returns_address": "https://gsp.example.com/taxpayerapi/v4.1/returns",
        "gst.client_id": "c", "gst.client_secret": "s", "gst.public_key": PUBLIC,
        "gsp.address": "https://gsp.example.com", "gsp.client_id": "c", "gsp.client_secret": "s", "gsp.public_key": PUBLIC}
    for name, value in names.items():
        admin.execute("INSERT INTO service_keys (name, value, hint) VALUES (%s, %s, '')", (name, vault.encrypt(name, value)))
    yield
    admin.execute("DELETE FROM service_keys WHERE name LIKE 'gs%'")


class Portal:
    """files is what it gives: the whole list, or a number of files for a long one."""

    def __init__(self):
        self.key, self.files, self.ended, self.spoilt = os.urandom(32), [], False, False

    def call(self, address, path, headers, body=None):
        assert headers["state-cd"] == "27" and headers["gstin"] == SHOP and headers["clientid"] == "c"
        if path == "authenticate":
            assert address.endswith("/v1.0")
            app_key = PRIVATE.decrypt(base64.b64decode(body["app_key"]), padding.PKCS1v15())
            if body["action"] == "OTPREQUEST":
                return {"status_cd": "1"}
            if gstn.open_up(app_key, body["otp"]) != b"575757":
                return {"status_cd": "0", "error": {"error_cd": "AUTH4034", "message": "Invalid OTP"}}
            return {"status_cd": "1", "auth_token": "tok", "expiry": 120, "sek": gstn.seal(app_key, self.key)}
        assert headers["auth-token"] == "tok" and address.endswith("/returns")
        asked = parse_qs(urlparse(path).query)
        assert asked["rtnprd"] == [f"{DAY:%m%Y}"]
        if self.ended:
            return {"status_cd": "0", "error": {"error_cd": "RET2B1010", "message": "Unauthorised"}}
        if not self.files:
            return {"status_cd": 0, "error": {"error_cd": "GTR2B-002", "message": "Not generated"}}
        number = asked.get("file_num")
        found = self.files[int(number[0]) - 1] if number else self.files[0] if len(self.files) == 1 else {
            "gstin": SHOP, "rtnprd": f"{DAY:%m%Y}", "fc": len(self.files)}
        one, text = os.urandom(32), base64.b64encode(json.dumps({"chksum": "x", "data": found}).encode())
        mark = hmac.digest(one, b"other" if self.spoilt else text, hashlib.sha256)
        return {"status_cd": "1", "data": gstn.seal(one, text), "rek": gstn.seal(self.key, one), "hmac": base64.b64encode(mark).decode()}


def listed(*rows):
    return json.loads(file({GUPTA: list(rows)}))["data"]


def test_the_list_comes_without_a_file(shop, keys, monkeypatch, admin):
    portal = Portal()
    monkeypatch.setattr(gst_portal, "call", portal.call)
    shop.regular_gst(SHOP)
    fetch = {"gstin": SHOP, "month": MONTH}
    assert shop.ok("GET", f"/api/gst-portal?gstin={SHOP}") == {"ready": True, "username": "", "open_until": None}
    assert shop.owner.post("/api/gst-portal/fetch", json=fetch).status_code == 409
    shop.ok("POST", "/api/gst-portal/code", json={"gstin": SHOP, "username": "guptastores"})
    wrong = shop.owner.post("/api/gst-portal/sign-in", json={"gstin": SHOP, "code": "111111"})
    assert wrong.status_code == 424 and "code is wrong" in wrong.text
    shop.ok("POST", "/api/gst-portal/sign-in", json={"gstin": SHOP, "code": "575757"})
    assert shop.ok("GET", f"/api/gst-portal?gstin={SHOP}")["open_until"]
    early = shop.owner.post("/api/gst-portal/fetch", json=fetch)
    assert early.status_code == 424 and "14th" in early.text
    portal.files = [listed(invoice("A-1", 1000))]
    assert shop.ok("POST", "/api/gst-portal/fetch", json=fetch)["documents"] == 1
    # A longer list, in two files, replaces it. One bill stands in both.
    portal.files = [listed(invoice("A-1", 1000), invoice("A-2", 500)), listed(invoice("A-2", 500), invoice("A-3", 700))]
    shop.ok("POST", "/api/gst-portal/fetch", json=fetch)
    rows = shop.ok("GET", f"/api/gst-match?month={MONTH}-01")["rows"]
    assert [row["number"] for row in rows] == ["A-1", "A-2", "A-3"]
    portal.spoilt = True
    assert "changed on its way" in shop.owner.post("/api/gst-portal/fetch", json=fetch).text
    portal.ended = True
    ended = shop.owner.post("/api/gst-portal/fetch", json=fetch)
    assert ended.status_code == 409 and "new code" in ended.text
    # Nobody can read the keys in the database.
    held = admin.execute("SELECT token, session_key FROM portal_sessions WHERE gstin = %s ORDER BY ends_at DESC LIMIT 1", (SHOP,)).fetchone()
    assert b"tok" not in held[0] and portal.key not in held[1]


def test_only_for_the_shops_own_gstin(shop, other_shop, keys):
    shop.regular_gst(SHOP)
    other = {"gstin": "27AAAAA0000A1Z5", "username": "someone"}
    assert shop.owner.post("/api/gst-portal/code", json=other).status_code == 404
    this_month = {"gstin": SHOP, "month": f"{today():%Y-%m}"}
    assert shop.owner.post("/api/gst-portal/fetch", json=this_month).status_code == 422


def test_without_a_provider(shop):
    shop.regular_gst(SHOP)
    assert shop.ok("GET", f"/api/gst-portal?gstin={SHOP}")["ready"] is False
    assert shop.owner.post("/api/gst-portal/code", json={"gstin": SHOP, "username": "guptastores"}).status_code == 409


def test_name_and_address_from_a_gstin(shop, keys, monkeypatch):
    sek = os.urandom(32)

    def call(address, path, headers, body=None):
        if path.endswith("auth"):
            login = json.loads(base64.b64decode(PRIVATE.decrypt(base64.b64decode(body["Data"]), padding.PKCS1v15())))
            return {"Status": 1, "Data": {"AuthToken": "tok", "Sek": gstn.seal(base64.b64decode(login["AppKey"]), sek)}}
        if not path.endswith(GUPTA):
            return {"Status": 0, "ErrorDetails": [{"ErrorCode": "3028", "ErrorMessage": "GSTIN is invalid"}]}
        return {"Status": 1, "Data": gstn.seal(sek, json.dumps({
            "Gstin": GUPTA, "TradeName": "GUPTA  TRADERS", "LegalName": "R GUPTA", "AddrBno": "12", "AddrFlno": None, "AddrBnm": "",
            "AddrSt": "MG Road", "AddrLoc": "Pune", "StateCode": 27, "AddrPncd": 411001, "TxpType": "COM", "Status": "CNL"}).encode())}
    monkeypatch.setattr(gstn, "call", call)
    shop.regular_gst(SHOP)
    assert shop.ok("GET", "/api/gstin-lookup") == {"ready": False}
    assert shop.owner.post(f"/api/gstin-lookup/{GUPTA}").status_code == 409
    connect(shop, einvoice__username="u", einvoice__password="p")
    assert shop.ok("GET", "/api/gstin-lookup") == {"ready": True}
    found = shop.ok("POST", f"/api/gstin-lookup/{GUPTA}")
    assert (found["name"], found["address"], found["city"], found["pincode"]) == ("GUPTA TRADERS", "12, MG Road", "Pune", "411001")
    assert (found["status"], found["active"], found["composition"]) == ("Cancelled", False, True)
    assert "GSTIN is invalid" in shop.owner.post("/api/gstin-lookup/27BBBBB0000B1Z5").text
