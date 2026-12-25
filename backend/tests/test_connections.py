"""Bill links, photos, paying online, automatic messages, and e-invoices sent straight away."""

import base64
import json
import os
from contextlib import contextmanager
from datetime import datetime, timedelta
from uuid import UUID, uuid4

import psycopg
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from app import automatic, gstn, messages, razorpay, vault, whatsapp
from app.core import IST, today
from app.jobs import caller_for

JPEG = b"\xff\xd8\xff" + b"0" * 100


def connect(shop, **keys):
    for name, value in keys.items():
        shop.ok("PUT", f"/api/connections/keys/{name.replace('__', '.')}", json={"value": value})


@contextmanager
def job(shop):
    me = shop.ok("GET", "/api/me")
    with psycopg.connect(os.environ["ADMIN_DATABASE_URL"], autocommit=True, row_factory=dict_row) as db, db.transaction():
        yield caller_for(db, UUID(me["business_id"]), UUID(me["id"]))


@pytest.fixture
def pays(monkeypatch):
    links = {}

    def call(keys, method, path, body=None):
        assert keys == ["rzp_test_shop", "a secret of the shop"]
        if method == "POST":
            links["plink_1"] = {"id": f"plink_{len(links) + 1}", "status": "created", "amount_paid": 0, "payments": None,
                                "short_url": "https://rzp.io/i/x", **body}
            return links["plink_1"]
        return next(iter(links.values()))
    monkeypatch.setattr(razorpay, "call", call)

    def pay():
        links["plink_1"].update(status="paid", amount_paid=links["plink_1"]["amount"], payments=[{"payment_id": "pay_9"}])
    return pay


def test_keys_are_never_shown_and_belong_to_one_shop(shop, other_shop, admin):
    connect(shop, razorpay__key_id="rzp_test_shop", razorpay__key_secret="a secret of the shop")
    assert "a secret" not in json.dumps(shop.ok("GET", "/api/connections"))
    changes = [c for c in shop.ok("GET", "/api/changes") if c["table_name"] == "shop_keys"]
    assert {c["after"]["name"] for c in changes} == {"razorpay.key_id", "razorpay.key_secret"}
    assert all(set(c["after"]) == {"name", "key"} for c in changes)
    assert shop.owner.put("/api/connections/keys/smtp.password", json={"value": "x"}).status_code == 404
    mine, theirs = (UUID(s.ok("GET", "/api/me")["business_id"]) for s in (shop, other_shop))
    admin.execute("INSERT INTO shop_keys (business_id, name, value, hint) SELECT %s, name, value, hint FROM shop_keys WHERE business_id = %s", (theirs, mine))
    with psycopg.connect(os.environ["ADMIN_DATABASE_URL"], row_factory=dict_row) as db:
        assert vault.load_shop(db, mine, "razorpay.key_id") == ["rzp_test_shop"]
        with pytest.raises(vault.NoSecretsKey):
            vault.load_shop(db, theirs, "razorpay.key_id")
    admin.execute("DELETE FROM shop_keys WHERE business_id = %s", (theirs,))  # Nobody can read it, also not the command that encrypts all keys again.
    shop.ok("DELETE", "/api/connections/keys/razorpay.key_id")
    assert shop.owner.post("/api/connections/check/razorpay").status_code == 409


def test_a_bill_link_shows_one_bill(shop, admin):
    meena = shop.party("customer", "Meena", phone="9811022222", address="MG Road")
    bill = shop.sell((shop.item("Soap", 5000), 1000), party=meena)
    token = shop.ok("POST", f"/api/bills/{bill['id']}/link")["token"]
    assert shop.ok("POST", f"/api/bills/{bill['id']}/link")["token"] == token
    visitor = TestClient(shop.app)
    found = visitor.get(f"/api/bill-link/{token}").json()
    assert (found["bill"]["number"], found["bill"]["total"], found["shop"]["name"]) == (bill["number"], 5000, "Test Shop")
    assert "9811022222" not in json.dumps(found) and "MG Road" not in json.dumps(found)
    assert visitor.get("/api/bill-link/wrong").status_code == 404
    with admin.transaction():
        admin.execute("ALTER TABLE bill_links DISABLE TRIGGER USER")
        admin.execute("UPDATE bill_links SET at = at - interval '2 years' WHERE token = %s", (token,))
        admin.execute("ALTER TABLE bill_links ENABLE TRIGGER USER")
    assert visitor.get(f"/api/bill-link/{token}").status_code == 404


def test_photos(shop, other_shop):
    soap = shop.item("Soap", 5000)
    path = f"/api/items/{soap['id']}/photo"
    assert shop.owner.put(path, content=b"<script>").status_code == 422
    assert shop.owner.put(path, content=JPEG + b"0" * 400_000).status_code == 413
    assert other_shop.owner.put(path, content=JPEG).status_code == 404
    shop.ok("PUT", path, content=JPEG)
    assert shop.owner.get(path).headers["content-type"] == "image/jpeg"
    visitor, public = TestClient(shop.app), f"/api/shop/{shop.code}/photos/{soap['id']}"
    assert visitor.get(public).status_code == 404  # The page is closed.
    shop.ok("PATCH", "/api/business", json={"online": "all"})
    assert visitor.get(public).content == JPEG
    assert visitor.get(f"/api/shop/{shop.code}").json()["items"][0]["photo"] > 0
    shop.ok("DELETE", path)
    assert shop.owner.get(path).status_code == 404


def test_paying_an_online_order(shop, pays):
    soap = shop.item("Soap", 5000)
    shop.ok("PATCH", "/api/business", json={"online": "all", "online_pay": True})
    visitor, order = TestClient(shop.app), str(uuid4())
    base = f"/api/shop/{shop.code}/orders"
    assert visitor.post(base, json={"id": order, "name": "Ravi", "phone": "98110 22222", "lines": [
        {"item_id": soap["id"], "qty": 2000}]}).status_code == 201
    assert visitor.get(f"{base}/{order}").json()["can_pay"] is False  # No keys yet.
    connect(shop, razorpay__key_id="rzp_test_shop", razorpay__key_secret="a secret of the shop")
    assert visitor.get(f"{base}/{order}").json()["can_pay"] is True
    link = visitor.post(f"{base}/{order}/pay").json()["link"]
    assert visitor.post(f"{base}/{order}/pay").json()["link"] == link
    assert visitor.get(f"{base}/{order}").json()["paid"] is False
    pays()
    found = visitor.get(f"{base}/{order}").json()
    assert (found["paid"], found["can_pay"], found["state"]) == (True, False, "new")
    assert "Ravi" not in json.dumps(found) and visitor.post(f"{base}/{order}/pay").status_code == 409
    step = f"/api/online-orders/{order}/steps"
    assert shop.owner.post(step, json={"state": "packed"}).status_code == 409
    shop.ok("POST", f"/api/online-orders/{order}/end", json={"kind": "taken"})
    shop.ok("POST", step, json={"state": "on_the_way"})
    row = shop.ok("GET", f"/api/online-orders?start={today()}&end={today()}")[0]
    assert (row["state"], row["paid"]) == ("on_the_way", True)
    assert visitor.get(f"{base}/{uuid4()}").status_code == 404


def test_the_counter_sees_the_money(shop, pays):
    ask = {"id": str(uuid4()), "amount": 5000}
    assert shop.owner.post("/api/payment-requests", json=ask).status_code == 409
    connect(shop, razorpay__key_id="rzp_test_shop", razorpay__key_secret="a secret of the shop")
    assert shop.ok("POST", "/api/payment-requests", json=ask) == shop.ok("POST", "/api/payment-requests", json=ask)
    path = f"/api/payment-requests/{ask['id']}"
    assert shop.ok("GET", path)["paid"] is False
    pays()
    assert shop.ok("GET", path)["paid"] is True


# ---- Messages ----


@pytest.fixture
def phone(monkeypatch):
    """What WhatsApp was asked to send, at noon."""
    out = []

    def call(held, path, body=None):
        out.append(body)
        if body["to"].endswith("0"):
            raise whatsapp.NotSent("not on WhatsApp")
        return {}

    class Noon(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 25, 12, tzinfo=IST)
    monkeypatch.setattr(whatsapp, "call", call)
    monkeypatch.setattr(automatic, "datetime", Noon)
    monkeypatch.setenv("PUBLIC_URL", "https://shop.example.com")
    return out


def values(body):
    return [one["text"] for one in body["template"]["components"][0]["parameters"]]


def test_dues_are_reminded_once_a_week(shop, phone):
    shop.party("customer", "Meena", phone="98110 22222", opening=12_345_650, credit_days=0)
    shop.party("customer", "Wrong", phone="98110 22220", opening=100, credit_days=0)
    shop.party("customer", "Not agreed", phone="98110 22223", opening=100)
    with job(shop) as caller:
        assert automatic.remind_dues(caller) == 0  # Not set up.
    connect(shop, whatsapp__phone_id="1", whatsapp__token="t" * 20)
    shop.ok("PATCH", "/api/connections/messages", json={"wa_due": "dues"})
    for times in (1, 0):
        with job(shop) as caller:
            assert automatic.remind_dues(caller) == times
    assert len(phone) == 2 and values(phone[0]) == ["Meena", "₹1,23,456.50", "Test Shop"]
    assert shop.ok("GET", "/api/connections")["sent"] == [
        {"kind": "due", "sent": 1, "failed": 1, "problem": "not on WhatsApp"}]


def test_new_bills_are_sent_with_their_link(shop, phone):
    connect(shop, whatsapp__phone_id="1", whatsapp__token="t" * 20)
    shop.ok("PATCH", "/api/connections/messages", json={"wa_bill": "bill"})
    shop.sell((shop.item("Soap", 5000), 1000), party=shop.party("customer", "Meena", phone="9811022222"))
    for times in (1, 0):
        with job(shop) as caller:
            assert automatic.send_bills(caller) == times
    link = values(phone[0])[3]
    assert TestClient(shop.app).get(f"/api/bill-link/{link.rsplit('/', 1)[1]}").status_code == 200


def test_refills_need_a_yes(shop, phone):
    connect(shop, whatsapp__phone_id="1", whatsapp__token="t" * 20)
    shop.ok("PATCH", "/api/connections/messages", json={"wa_refill": "refill"})
    pill = shop.item("Pill", 5000)
    for ok in (False, True):
        shop.sell((pill, 1000), rx={"patient": "Ravi", "doctor": "Dr Mehta", "phone": "9811022222",
                                    "refill_on": str(today() + timedelta(days=2)), "refill_ok": ok})
    with job(shop) as caller:
        assert automatic.remind_refills(caller) == 1


def test_the_evening_email(shop, admin, monkeypatch):
    out = []

    class Evening(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.combine(today(), datetime.min.time(), IST).replace(hour=22)
    monkeypatch.setattr(automatic, "datetime", Evening)
    monkeypatch.setattr(messages, "keys_for", lambda db, kind: ["k"])
    monkeypatch.setattr(messages, "send_email", lambda keys, to, subject, text: out.append((to, text)))
    shop.add("ravi")
    assert shop.sign_in("ravi").post("/api/me/summary", json={"on": True}).status_code == 403
    shop.ok("POST", "/api/me/summary", json={"on": True})
    shop.sell((shop.item("Soap", 5000), 1000))
    with job(shop) as caller:
        assert automatic.send_summaries(caller) == 0  # The address is not proven.
    admin.execute("UPDATE users SET email = %s, email_verified_at = now() WHERE id = %s",
                  (f"{shop.code}@example.com", shop.ok("GET", "/api/me")["id"]))
    for times in (1, 0):
        with job(shop) as caller:
            assert automatic.send_summaries(caller) == times
    assert len(out) == 1 and "Sales: ₹50 in 1 bills" in out[0][1]


# ---- E-invoices ----


def test_an_einvoice_goes_straight_to_the_portal(shop, admin, monkeypatch):
    """A stand-in for the government's system that really opens what was sealed."""
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = private.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    sek, seen = os.urandom(32), []

    def call(address, path, headers, body=None):
        if path.endswith("auth"):
            login = json.loads(base64.b64decode(private.decrypt(base64.b64decode(body["Data"]), padding.PKCS1v15())))
            if login["Password"] != "right":
                return {"Status": 0, "ErrorDetails": [{"ErrorCode": "1005", "ErrorMessage": "Invalid login"}]}
            return {"Status": 1, "Data": {"AuthToken": "tok", "Sek": gstn.seal(base64.b64decode(login["AppKey"]), sek)}}
        assert headers["AuthToken"] == "tok"
        if body:
            seen.append(json.loads(gstn.open_up(sek, body["Data"])))
        if path.endswith("ewaybill"):
            return {"Status": 1, "Data": gstn.seal(sek, json.dumps(
                {"EwbNo": 123456789012, "EwbValidTill": "2026-12-27 23:59:00"}).encode())}
        if "/irn/" not in path:  # As if an earlier answer was lost.
            return {"Status": 0, "InfoDtls": [{"InfCd": "DUPIRN", "Desc": {"Irn": "a" * 64}}]}
        return {"Status": 1, "Data": gstn.seal(sek, json.dumps(
            {"Irn": "a" * 64, "AckNo": 112, "AckDt": "2026-12-25 10:00:00", "SignedQRCode": "qr"}).encode())}
    monkeypatch.setattr(gstn, "call", call)
    names = {"gsp.address": "https://gsp.example.com", "gsp.client_id": "c", "gsp.client_secret": "s", "gsp.public_key": public}
    shop.regular_gst()
    store = shop.ok("GET", "/api/stores")[0]["id"]
    place = {"address": "MG Road", "city": "Pune", "pincode": "411001"}
    shop.ok("PATCH", f"/api/stores/{store}", json=place)
    buyer = shop.party("customer", "Mehta Traders", gstin="27ABCDE1234F1Z5", **place)
    bill = shop.sell((shop.item("Soap", 11800, 1800, hsn="3401"), 1000), party=buyer, party_name="Mehta Traders",
                     party_gstin="27ABCDE1234F1Z5")
    path = f"/api/einvoices/{bill['id']}/send"
    assert shop.owner.post(path).status_code == 409
    try:
        for name, value in names.items():
            admin.execute("INSERT INTO service_keys (name, value, hint) VALUES (%s, %s, '')", (name, vault.encrypt(name, value)))
        connect(shop, einvoice__username="u", einvoice__password="wrong")
        refused = shop.owner.post(path)
        assert refused.status_code == 424 and "Invalid login" in refused.text
        connect(shop, einvoice__password="right")
        assert shop.ok("POST", path)["number"] == shop.ok("POST", path)["number"] == "a" * 64
        assert seen[0]["DocDtls"]["No"] == bill["number"]
        trip = {"to_address": "FC Road", "to_city": "Pune", "to_pincode": "411004", "km": 5, "vehicle": "MH 12 AB 1234"}
        assert shop.ok("POST", f"/api/eway/{bill['id']}/send", json=trip)["number"] == "123456789012"
        assert (seen[1]["Irn"], seen[1]["VehNo"]) == ("a" * 64, "MH12AB1234")
    finally:
        admin.execute("DELETE FROM service_keys WHERE name LIKE 'gsp.%'")
    codes = shop.ok("GET", f"/api/bills/{bill['id']}")["codes"]
    assert {c["kind"]: c["day"] for c in codes} == {"einvoice": "2026-12-25", "eway": "2026-12-27"}
