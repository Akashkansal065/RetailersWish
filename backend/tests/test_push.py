"""Alerts on phones: the encryption that the standards ask for, who hears what, and when it stops."""

import json
import os
import threading
import time
from uuid import uuid4

import psycopg
import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from psycopg.rows import dict_row
from test_connections import job

from app import jobs, push


def private_key(text):
    return ec.derive_private_key(int.from_bytes(push.unb64(text)), ec.SECP256R1())


def test_the_example_of_rfc_8291():
    mine = private_key("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw")
    sent = push.encrypted(
        b"When I grow up, I want to be a watermelon", "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
        "BTBZMqHH6r4Tts7J_aSIgg", mine, push.unb64("DGv6ra1nlYgDCS1FRnbzlw"))
    assert push.b64(sent) == (
        "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPT"
        "pK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")


class Phone:
    """What a browser keeps, and how it reads a message."""

    def __init__(self):
        self.private, self.auth = ec.generate_private_key(ec.SECP256R1()), os.urandom(16)
        self.endpoint = f"https://fcm.googleapis.com/fcm/send/{uuid4()}"
        self.p256dh = push.b64(push.point(self.private.public_key()))

    def agree(self, shop, *kinds, who=None):
        key = shop.ok("GET", "/api/me/alerts", who)["key"]
        return shop.ok("POST", "/api/me/alerts", who, json={
            "endpoint": self.endpoint, "p256dh": self.p256dh, "auth": push.b64(self.auth), "server_key": key, "kinds": kinds})

    def read(self, sent):
        salt, length = sent[:16], sent[20]
        theirs, rest = sent[21:21 + length], sent[21 + length:]
        shared = self.private.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), theirs))
        secret = push.derive(shared, self.auth, b"WebPush: info\0" + push.unb64(self.p256dh) + theirs, 32)
        key, nonce = push.derive(secret, salt, b"Content-Encoding: aes128gcm\0", 16), push.derive(secret, salt, b"Content-Encoding: nonce\0", 12)
        return json.loads(AESGCM(key).decrypt(nonce, rest, None).rstrip(b"\x02"))


@pytest.fixture
def heard(monkeypatch):
    """What reached which phone."""
    messages = []
    monkeypatch.setattr(push, "deliver", lambda device, message: messages.append((device["endpoint"], message["title"], message["body"])))
    return messages


def send(shop):
    """Other shops of the tests may have alerts waiting too, which nobody here wants to hear."""
    with psycopg.connect(os.environ["ADMIN_DATABASE_URL"], autocommit=True, row_factory=dict_row) as db:
        push.send_waiting(db)


def test_everyone_hears_only_what_their_role_allows(shop, heard):
    shop.ok("PATCH", "/api/business", json={"discount_limit": 5, "online": "all"})
    soap = shop.item("Soap", 10000, opening=10_000, low_stock=5000, online=True)
    shop.new_role("Till", "billing.counter.edit")
    shop.add("ravi", "Till")
    ravi = shop.sign_in("ravi")
    assert "stock" not in shop.ok("GET", "/api/me/alerts", ravi)["kinds"]
    owner, cashier = Phone(), Phone()
    owner.agree(shop, "order", "discount", "stock")
    cashier.agree(shop, "order", "discount", "stock", who=ravi)
    shop.sell((soap, 1000, 3000), who=ravi)
    shop.sell((soap, 1000, 100), who=ravi)
    send(shop)
    mine = [one for one in heard if one[0] == owner.endpoint]
    assert [one[1] for one in mine] == ["₹30 off on one bill"] and "Ravi gave more" in mine[0][2]
    # An order of a customer, who signs in nowhere.
    order = {"id": str(uuid4()), "name": "Asha", "phone": "98200 12345", "address": "4 Hill Road", "note": "", "lines": [{"item_id": soap["id"], "qty": 2000}]}
    assert shop.sign_in("anita").post(f"/api/shop/{shop.code}/orders", json=order).status_code == 201
    send(shop)
    assert (owner.endpoint, "New online order", "1 item for ₹200") in heard and "Asha" not in str(heard)
    # The stock falls to its level once, and is told once, until there was enough again.
    shop.sell((soap, 3000))
    for _ in range(2):
        with job(shop) as caller:
            push.low_stock(caller)
        send(shop)
    assert [one[2] for one in heard if one[1] == "1 item is running low"] == ["Soap"]


def test_alerts_end_with_the_sign_in(shop, admin, heard):
    shop.ok("PATCH", "/api/business", json={"discount_limit": 5})
    soap = shop.item("Soap", 10000, opening=10_000)
    phone, second = Phone(), shop.sign_in("anita")
    phone.agree(shop, "discount", who=second)
    count = "SELECT count(*) FROM push_devices WHERE endpoint = %s"
    assert admin.execute(count, (phone.endpoint,)).fetchone()[0] == 1
    lost = next(one for one in shop.ok("GET", "/api/sessions") if not one["mine"])
    shop.ok("DELETE", f"/api/sessions/{lost['id']}")
    assert admin.execute(count, (phone.endpoint,)).fetchone()[0] == 0
    shop.sell((soap, 1000, 3000))
    send(shop)
    assert not [one for one in heard if one[0] == phone.endpoint]


def test_a_browser_belongs_to_whoever_signed_in_last(shop, other_shop, admin):
    phone = Phone()
    phone.agree(shop, "order")
    phone.agree(other_shop, "order")
    rows = admin.execute("SELECT b.code FROM push_devices d JOIN businesses b ON b.id = d.business_id WHERE endpoint = %s", (phone.endpoint,)).fetchall()
    assert rows == [(other_shop.code,)]


@pytest.mark.parametrize("address", [
    "http://fcm.googleapis.com/x", "https://localhost/x", "https://evil.example/fcm.googleapis.com", "https://fcm.googleapis.com.evil.example/x",
    "https://evilfcm.googleapis.com.example/", "https://user@fcm.googleapis.com/x", "https://fcm.googleapis.com:8000/x", "https://notfcm.googleapis.com/x"])
def test_the_server_calls_only_real_push_services(shop, address):
    phone = Phone()
    phone.endpoint = address
    with pytest.raises(AssertionError, match="422"):
        phone.agree(shop, "order")


def test_what_goes_out(shop, admin, monkeypatch):
    phone, calls, answer = Phone(), [], []

    class Opener:
        def open(self, request, timeout):
            calls.append(request)
            if answer:
                raise push.HTTPError(request.full_url, answer[0], "", {}, None)
            return open(os.devnull)
    monkeypatch.setattr(push, "build_opener", lambda *_: Opener())
    phone.agree(shop, "order")
    shop.ok("POST", "/api/me/alerts/test", json={"endpoint": phone.endpoint})
    [request] = calls
    assert phone.read(request.data)["title"] == "Alerts work on this phone"
    token, public = request.headers["Authorization"].removeprefix("vapid t=").split(", k=")
    head, body, signature = token.split(".")
    raw = push.unb64(signature)
    server = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), push.unb64(public))
    good = encode_dss_signature(int.from_bytes(raw[:32]), int.from_bytes(raw[32:]))
    server.verify(good, f"{head}.{body}".encode(), ec.ECDSA(hashes.SHA256()))
    with pytest.raises(InvalidSignature):
        server.verify(good, f"{head}.{body}x".encode(), ec.ECDSA(hashes.SHA256()))
    told = json.loads(push.unb64(body))
    assert told["aud"] == "https://fcm.googleapis.com" and time.time() < told["exp"] < time.time() + 86400
    answer.append(410)
    assert shop.owner.post("/api/me/alerts/test", json={"endpoint": phone.endpoint}).status_code == 409
    # After a change of SECRETS_KEY the old one still reaches the phone, until it is taken out.
    answer.clear()
    old = os.environ["SECRETS_KEY"]
    monkeypatch.setenv("SECRETS_KEY", f"{'22' * 32},{old}")
    shop.ok("POST", "/api/me/alerts/test", json={"endpoint": phone.endpoint})
    monkeypatch.setenv("SECRETS_KEY", "22" * 32)
    assert shop.owner.post("/api/me/alerts/test", json={"endpoint": phone.endpoint}).status_code == 409


def test_the_job_wakes_up_at_once(shop, admin, heard):
    phone = Phone()
    phone.agree(shop, "order")
    business = admin.execute("SELECT id FROM businesses WHERE code = %s", (shop.code,)).fetchone()[0]
    waiter = threading.Thread(target=jobs.alerts_for, args=(os.environ["ADMIN_DATABASE_URL"], 5))
    waiter.start()
    time.sleep(0.5)
    push.tell(admin, business, None, "order", "New online order", "At once", "online-orders")
    until = time.monotonic() + 3
    while not heard and time.monotonic() < until:
        time.sleep(0.05)
    assert (phone.endpoint, "New online order", "At once") in heard
    waiter.join()
