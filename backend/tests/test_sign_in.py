"""Signing in with an email address, a phone, a code or Google."""

import base64
import json
import time
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import pytest
from conftest import PASSWORD
from fastapi.testclient import TestClient

from app import messages, sign_in, vault

KEYS = {
    "smtp.host": "mail.test", "smtp.port": "587", "smtp.username": "u", "smtp.password": "p",
    "smtp.from": "RetailersWish <login@retailerswish.test>", "msg91.auth_key": "k", "msg91.template_id": "t",
    "google.client_id": "client.test", "google.client_secret": "s",
}


@pytest.fixture
def outbox(server, admin, monkeypatch):
    """Everything is set up. Holds (kind, address, code) of each message."""
    sent = []
    for name, value in KEYS.items():
        admin.execute("INSERT INTO service_keys (name, value, hint) VALUES (%s, %s, '') ON CONFLICT (name) "
                      "DO UPDATE SET value = excluded.value", (name, vault.encrypt(name, value)))
    admin.execute("DELETE FROM proofs")
    monkeypatch.setattr(messages, "send_code", lambda kind, keys, to, code: sent.append((kind, to, code)))
    yield sent
    admin.execute("DELETE FROM service_keys")
    admin.execute("DELETE FROM proofs")
    admin.execute("DELETE FROM sign_ups")


def visitor(server):
    return TestClient(server)


def an_email():
    return f"p{uuid4().hex[:12]}@gmail.com"


def a_phone():
    return f"9{uuid4().int % 10**9:09d}"


def add(shop, username, **more):
    body = {"username": username, "name": username.title(), "role_id": shop.role("Cashier"), "password": PASSWORD, **more}
    reply = shop.owner.post("/api/users", json={key: value for key, value in body.items() if value is not None})
    assert reply.status_code == 201, reply.text
    return reply.json()["id"]


def prove(browser, outbox, purpose="sign-in", **address):
    """Ask for a code, and type the one that came."""
    asked = browser.post("/api/codes", json={**address, "purpose": purpose})
    assert asked.status_code == 201, asked.text
    reply = browser.post(f"/api/codes/{asked.json()['id']}", json={"code": outbox[-1][2]})
    assert reply.status_code == 204, reply.text


def enter(browser, number=0):
    people = browser.get("/api/proof").json()["people"]
    return browser.post("/api/login/proof", json={"id": people[number]["id"]})


# ---- A password with an address ----


def test_email_or_phone_and_password(server, shop):
    email, phone = an_email(), a_phone()
    add(shop, "ravi", email=email.upper(), phone=f"0{phone[:5]} {phone[5:]}")
    for body in ({"email": email}, {"phone": f"+91 {phone}"}):
        browser = visitor(server)
        assert browser.post("/api/login", json={**body, "password": "wrong password"}).status_code == 401
        assert browser.post("/api/login", json={**body, "password": PASSWORD}).status_code == 204
        assert browser.get("/api/me").json()["username"] == "ravi"


def test_same_address_and_password_in_two_shops_asks_which(server, shop, other_shop):
    email = an_email()
    add(shop, "ravi", email=email)
    add(other_shop, "ravi2", email=email)
    browser = visitor(server)
    reply = browser.post("/api/login", json={"email": email, "password": PASSWORD})
    assert reply.status_code == 200 and "session" not in browser.cookies
    assert {one["shop_code"] for one in reply.json()["people"]} == {shop.code, other_shop.code}
    chosen = {"email": email, "password": PASSWORD, "shop_code": other_shop.code}
    assert browser.post("/api/login", json=chosen).status_code == 204
    assert browser.get("/api/me").json()["shop_code"] == other_shop.code


def test_wrong_passwords_for_an_address_are_limited(server, shop):
    email = an_email()
    add(shop, "ravi", email=email)
    browser = visitor(server)
    replies = [browser.post("/api/login", json={"email": one, "password": "wrong password"})
               for one in (email, an_email())]
    assert {(r.status_code, r.text) for r in replies} == {(401, replies[0].text)}
    for _ in range(9):
        browser.post("/api/login", json={"email": email, "password": "wrong password"})
    assert browser.post("/api/login", json={"email": email, "password": PASSWORD}).status_code == 429
    log = shop.ok("GET", "/api/sign-ins")
    assert (log[0]["name"], log[0]["ok"]) == ("Ravi", False)


@pytest.mark.parametrize("body", [
    {}, {"username": "ravi"}, {"email": "a@b.co", "phone": "9811022222"}, {"email": "a@b.co,c@d.co"},
    {"phone": "12345"}, {"phone": "+1 415 555 0100"},
])
def test_unclear_logins_are_refused(server, body):
    assert visitor(server).post("/api/login", json={**body, "password": PASSWORD}).status_code == 422


# ---- Codes ----


@pytest.mark.parametrize("kind", ["email", "phone"])
def test_sign_in_with_a_code(server, shop, outbox, kind):
    address = an_email() if kind == "email" else a_phone()
    add(shop, "ravi", password=None, **{kind: address})
    browser = visitor(server)
    prove(browser, outbox, **{kind: address})
    assert outbox[-1][:2] == (kind, address if kind == "email" else f"+91{address}")
    assert browser.get("/api/me").status_code == 401  # A proof alone is not a session.
    assert enter(browser).status_code == 204
    assert browser.get("/api/me").json()["username"] == "ravi"
    assert browser.get("/api/me/login").json()[f"{kind}_proven"]
    assert shop.ok("GET", "/api/sign-ins")[0]["how"] == kind
    # It works once, even for someone who copied the cookie.
    again = TestClient(server, cookies={"proof": browser.cookies.get("proof") or "x"})
    assert again.get("/api/proof").status_code == 410


def test_an_unknown_address_gets_the_same_answer_and_no_message(server, shop, outbox):
    email = an_email()
    add(shop, "ravi", email=email)
    known = visitor(server).post("/api/codes", json={"email": email})
    unknown = visitor(server).post("/api/codes", json={"email": an_email()})
    assert (known.status_code, known.json().keys()) == (unknown.status_code, unknown.json().keys())
    assert [to for _, to, _ in outbox] == [email]
    replies = [visitor(server).post(f"/api/codes/{one.json()['id']}", json={"code": "000000"})
               for one in (known, unknown)]
    assert {(r.status_code, r.text) for r in replies} == {(400, replies[0].text)} or outbox[0][2] == "000000"


def test_a_code_allows_five_tries(server, shop, outbox):
    email = an_email()
    add(shop, "ravi", email=email)
    browser = visitor(server)
    code_id = browser.post("/api/codes", json={"email": email}).json()["id"]
    right = outbox[-1][2]
    wrong = "111111" if right != "111111" else "222222"
    for _ in range(5):
        assert browser.post(f"/api/codes/{code_id}", json={"code": wrong}).status_code == 400
    assert browser.post(f"/api/codes/{code_id}", json={"code": right}).status_code == 410


def test_a_code_and_a_proof_run_out(server, shop, outbox, admin):
    email = an_email()
    add(shop, "ravi", email=email)
    browser = visitor(server)
    code_id = browser.post("/api/codes", json={"email": email}).json()["id"]
    admin.execute("UPDATE proofs SET at = at - interval '11 minutes'")
    assert browser.post(f"/api/codes/{code_id}", json={"code": outbox[-1][2]}).status_code == 410
    prove(browser, outbox, email=email)
    admin.execute("UPDATE proofs SET proven_at = proven_at - interval '16 minutes'")
    assert browser.get("/api/proof").status_code == 410


def test_codes_are_limited(server, shop, outbox, admin):
    email = an_email()
    add(shop, "ravi", email=email)
    browser = visitor(server)
    assert browser.post("/api/codes", json={"email": email}).status_code == 201
    assert browser.post("/api/codes", json={"email": email}).status_code == 429  # within 30 seconds
    for _ in range(4):
        admin.execute("UPDATE proofs SET at = at - interval '31 seconds'")
        assert browser.post("/api/codes", json={"email": email}).status_code == 201
    admin.execute("UPDATE proofs SET at = at - interval '31 seconds'")
    assert browser.post("/api/codes", json={"email": email}).status_code == 429  # five in an hour
    for _ in range(25):
        assert browser.post("/api/codes", json={"email": an_email()}).status_code == 201
    assert browser.post("/api/codes", json={"email": an_email()}).status_code == 429  # one place asks too much


def test_sign_ups_cannot_send_messages_without_end(server, outbox, monkeypatch):
    monkeypatch.setattr(sign_in, "PER_NEW_HOUR", 2)
    replies = [visitor(server).post("/api/codes", json={"phone": a_phone(), "purpose": "sign-up"}) for _ in range(3)]
    assert [one.status_code for one in replies] == [201, 201, 429]
    assert visitor(server).post("/api/codes", json={"phone": a_phone()}).status_code == 201  # Signing in goes on.


def test_a_proof_opens_only_the_right_logins(server, shop, other_shop, outbox):
    email = an_email()
    add(shop, "ravi", email=email)
    add(other_shop, "ravi", email=email)
    stranger = add(shop, "meena", email=an_email())
    browser = visitor(server)
    prove(browser, outbox, email=email)
    assert len(browser.get("/api/proof").json()["people"]) == 2
    assert browser.post("/api/login/proof", json={"id": stranger}).status_code == 404
    assert enter(browser, 1).status_code == 204


def test_blocked_and_removed_people_stay_out(server, shop, outbox, admin):
    email, gone = an_email(), an_email()
    ravi, meena = add(shop, "ravi", email=email), add(shop, "meena", email=gone)
    admin.execute("UPDATE users SET blocked_reason = 'Misuse' WHERE id = %s", (ravi,))
    browser = visitor(server)
    prove(browser, outbox, email=email)
    refused = enter(browser)
    assert refused.status_code == 403 and "Misuse" in refused.json()["detail"]
    shop.ok("DELETE", f"/api/users/{meena}")
    before = len(outbox)
    assert browser.post("/api/codes", json={"email": gone}).status_code == 201
    assert len(outbox) == before
    add(shop, "meena2", email=gone)  # The address is free again.


def test_without_keys_a_code_is_refused_and_a_password_is_needed(server, shop):
    assert visitor(server).post("/api/codes", json={"email": an_email()}).status_code == 409
    assert visitor(server).get("/api/google", follow_redirects=False).status_code == 409
    assert visitor(server).get("/api/sign-up").json()["ways"] == {"email": False, "phone": False, "google": False}
    reply = shop.owner.post("/api/users", json={
        "username": "x1", "name": "X", "role_id": shop.role("Cashier"), "email": an_email()})
    assert reply.status_code == 422


def test_a_code_that_could_not_be_sent_is_reported(server, shop, outbox, admin, monkeypatch):
    def fail(*_):
        raise messages.NotSent("MSG91 says: no balance")
    monkeypatch.setattr(messages, "send_code", fail)
    phone = a_phone()
    add(shop, "ravi", phone=phone)
    assert visitor(server).post("/api/codes", json={"phone": phone}).status_code == 201
    assert "no balance" in admin.execute("SELECT message FROM error_log ORDER BY id DESC LIMIT 1").fetchone()[0]
    joining = visitor(server).post("/api/codes", json={"phone": a_phone(), "purpose": "sign-up"})
    assert joining.status_code == 424 and "no balance" in joining.json()["detail"]


# ---- A forgotten password, and my own addresses ----


def test_a_code_replaces_a_forgotten_password(server, shop, outbox, admin):
    email = an_email()
    add(shop, "ravi", email=email)
    browser = visitor(server)
    prove(browser, outbox, email=email)
    enter(browser)
    assert browser.post("/api/me/password", json={"new": "a brand new one"}).status_code == 204
    shop.sign_in("ravi", "a brand new one")
    # Later the same session needs the password again.
    admin.execute("UPDATE sessions SET created_at = created_at - interval '16 minutes'")
    assert browser.post("/api/me/password", json={"new": "yet another one"}).status_code == 400


def test_a_counter_left_open_cannot_be_taken_over(shop, outbox):
    """Someone finds the owner signed in, and tries to add their own phone."""
    assert shop.owner.post("/api/me/password", json={"new": "not my password"}).status_code == 400
    asked = shop.ok("POST", "/api/me/codes", json={"phone": a_phone()})
    shop.ok("POST", f"/api/codes/{asked['id']}", json={"code": outbox[-1][2]})
    assert shop.owner.post("/api/me/addresses", json={}).status_code == 400
    assert shop.owner.get("/api/me/login").json()["phone"] is None
    me = shop.owner.get("/api/me").json()["id"]
    assert shop.owner.patch(f"/api/users/{me}", json={"phone": a_phone()}).status_code == 409


def test_add_change_and_remove_my_address(server, shop, outbox):
    email = an_email()
    asked = shop.ok("POST", "/api/me/codes", json={"email": email})
    shop.ok("POST", f"/api/codes/{asked['id']}", json={"code": outbox[-1][2]})
    # This code is for adding the address. It does not sign anyone in or open a shop.
    assert shop.owner.get("/api/proof").json()["people"] == []
    assert shop.owner.post("/api/login/proof", json={"id": str(uuid4())}).status_code == 410
    shop.ok("POST", "/api/me/addresses", json={"password": PASSWORD})
    mine = shop.ok("GET", "/api/me/login")
    assert (mine["email"], mine["email_proven"], mine["phone"]) == (email, True, None)
    shop.ok("POST", "/api/me/addresses/remove", json={"password": PASSWORD, "kind": "email"})
    assert shop.ok("GET", "/api/me/login")["email"] is None


def test_another_persons_proof_does_not_add_an_address(shop, outbox):
    add(shop, "ravi")
    ravi = shop.sign_in("ravi")
    asked = shop.ok("POST", "/api/me/codes", json={"email": an_email()})
    shop.ok("POST", f"/api/codes/{asked['id']}", ravi, json={"code": outbox[-1][2]})
    assert ravi.post("/api/me/addresses", json={"password": PASSWORD}).status_code == 410


def test_the_only_way_in_cannot_be_removed(server, shop, outbox):
    email = an_email()
    add(shop, "ravi", email=email, password=None)
    browser = visitor(server)
    prove(browser, outbox, email=email)
    enter(browser)
    assert browser.post("/api/me/addresses/remove", json={"kind": "email"}).status_code == 409
    browser.post("/api/me/password", json={"new": PASSWORD})
    assert browser.post("/api/me/addresses/remove", json={"kind": "email"}).status_code == 204


def test_an_address_belongs_to_one_person_in_a_shop(shop):
    email = an_email()
    add(shop, "ravi", email=email)
    again = shop.owner.post("/api/users", json={
        "username": "meena", "name": "M", "role_id": shop.role("Cashier"), "password": PASSWORD, "email": email})
    assert again.status_code == 409 and "email address" in again.json()["detail"]


def test_a_new_address_from_the_owner_closes_the_old_one(server, shop, outbox):
    old, new = an_email(), an_email()
    ravi = add(shop, "ravi", email=old)
    browser = visitor(server)
    prove(browser, outbox, email=old)
    shop.ok("PATCH", f"/api/users/{ravi}", json={"email": new})
    assert browser.get("/api/proof").json()["people"] == []
    row = next(one for one in shop.ok("GET", "/api/users") if one["id"] == ravi)
    assert (row["email"], row["has_password"]) == (new, True)
    shop.ok("PATCH", f"/api/users/{ravi}", json={"email": None})


# ---- Signing up ----


def form(**more):
    return {"shop": "New Shop", "code": f"new-{uuid4().hex[:10]}", "name": "Neha", "phone": "98110 22222",
            "username": "neha", "password": PASSWORD, "agreed": True, **more}


def test_sign_up_needs_a_code_and_keeps_the_address(server, outbox):
    phone, browser = a_phone(), visitor(server)
    body = form(phone=phone)
    assert browser.post("/api/sign-up", json=body).status_code == 428
    prove(browser, outbox, "sign-up", phone=phone)
    assert browser.post("/api/sign-up", json=form(phone=a_phone())).status_code == 428  # a code for another phone
    assert browser.post("/api/sign-up", json=body).status_code == 201
    assert browser.post("/api/sign-up", json=form(phone=phone)).status_code == 428  # used up
    assert browser.post("/api/login", json={"phone": phone, "password": PASSWORD}).status_code == 204
    mine = browser.get("/api/me/login").json()
    assert (mine["phone"], mine["phone_proven"], mine["email"]) == (f"+91{phone}", True, None)


def test_someone_elses_email_on_the_form_never_opens_the_shop(server, outbox):
    """Only the proven address becomes a way in. Otherwise the real owner of the other one
    could end up in a stranger's shop."""
    phone, victim, browser = a_phone(), an_email(), visitor(server)
    prove(browser, outbox, "sign-up", phone=phone)
    assert browser.post("/api/sign-up", json=form(phone=phone, email=victim)).status_code == 201
    assert browser.post("/api/login", json={"email": victim, "password": PASSWORD}).status_code == 401


# ---- Google ----


@pytest.fixture
def google(outbox, monkeypatch):
    """Google, as far as our server can tell. Change claims to be someone else."""
    claims = {"sub": uuid4().hex, "email": an_email(), "email_verified": True, "name": "Ravi K"}
    seen = {}

    def tokens(keys, **fields):
        seen.update(fields)
        body = {"iss": "https://accounts.google.com", "aud": keys[0], "exp": time.time() + 3600,
                "nonce": seen["nonce"], **claims}
        return 200, {"id_token": f"x.{base64.urlsafe_b64encode(json.dumps(body).encode()).decode().rstrip('=')}.x"}

    def go(browser, then="sign-in"):
        away = browser.get(f"/api/google?then={then}", follow_redirects=False)
        asked = parse_qs(urlparse(away.headers["location"]).query)
        seen["nonce"] = asked["nonce"][0]
        return browser.get("/api/google/back", params={"state": asked["state"][0], "code": "c"},
                           follow_redirects=False).headers["location"]

    monkeypatch.setattr(messages, "google_tokens", tokens)
    go.claims = claims
    return go


def test_google_signs_in_and_is_remembered(server, shop, google):
    ravi = add(shop, "ravi", email=google.claims["email"])
    browser = visitor(server)
    assert google(browser) == "/#/google?google"
    assert enter(browser).status_code == 204
    assert browser.get("/api/me/login").json()["google_email"] == google.claims["email"]
    google.claims["email"] = an_email()  # A new address at Google is still the same account.
    again = visitor(server)
    google(again)
    assert again.get("/api/proof").json()["people"][0]["id"] == ravi
    assert enter(again).status_code == 204


def test_google_opens_a_login_only_by_an_address_that_google_runs(server, shop, google):
    google.claims["email"] = f"{uuid4().hex[:8]}@oldcompany.in"
    add(shop, "ravi", email=google.claims["email"])
    browser = visitor(server)
    google(browser)
    assert browser.get("/api/proof").json()["people"] == []
    google.claims["hd"] = "oldcompany.in"  # Google Workspace runs it.
    google(browser)
    assert len(browser.get("/api/proof").json()["people"]) == 1


def test_another_google_account_with_the_same_address_stays_out(server, shop, google):
    add(shop, "ravi", email=google.claims["email"])
    browser = visitor(server)
    google(browser)
    enter(browser)
    google.claims["sub"] = "somebody else"
    google(browser)
    assert browser.get("/api/proof").json()["people"] == []


def test_connect_and_disconnect_google(server, shop, google):
    assert google(shop.owner, "account") == "/#/account?google"
    assert shop.owner.post("/api/me/addresses", json={"password": "wrong password"}).status_code == 400
    shop.ok("POST", "/api/me/addresses", json={"password": PASSWORD})
    browser = visitor(server)
    google(browser)
    assert enter(browser).status_code == 204
    shop.ok("POST", "/api/me/addresses/remove", json={"password": PASSWORD, "kind": "google"})
    google(browser)
    assert browser.get("/api/proof").json()["people"] == []


def test_google_can_open_a_shop(server, google):
    browser, email = visitor(server), google.claims["email"]
    google(browser)
    assert browser.get("/api/proof").json() == {"kind": "google", "address": email, "name": "Ravi K", "people": []}
    assert browser.post("/api/sign-up", json=form(email=email)).status_code == 201
    google(browser)
    assert enter(browser).status_code == 204
    mine = browser.get("/api/me/login").json()
    assert (mine["email"], mine["email_proven"], mine["google_email"]) == (email, True, email)


@pytest.mark.parametrize("claim", [
    {"nonce": "another"}, {"aud": "another app"}, {"iss": "https://evil.test"}, {"exp": 1}, {"sub": None, "email": 5, "nonce": None},
])
def test_a_wrong_answer_from_google_signs_nobody_in(server, shop, google, claim):
    add(shop, "ravi", email=google.claims["email"])
    google.claims.update(claim)
    browser = visitor(server)
    assert google(browser) == "/#/google?google=failed"
    assert browser.get("/api/proof").status_code == 410


def test_a_link_from_someone_else_does_not_sign_in(server, google):
    browser = visitor(server)
    back = browser.get("/api/google/back?state=x&code=c", follow_redirects=False)
    assert back.headers["location"] == "/#/google?google=late" and "proof" not in browser.cookies
    browser.get("/api/google", follow_redirects=False)
    back = browser.get("/api/google/back?state=wrong&code=c", follow_redirects=False)
    assert back.headers["location"] == "/#/google?google=late"


# ---- The panel ----


def test_the_panel_checks_the_keys(panel, outbox, monkeypatch):
    groups = {one["id"]: one for one in panel.ok("GET", "/api/keys")["groups"]}
    assert {"email", "sms", "google"} <= groups.keys()
    panel.ok("PUT", "/api/keys/smtp.host", json={"value": "smtp.example.com"})
    panel.ok("PUT", "/api/keys/smtp.password", json={"value": "very secret password"})
    shown = {key["name"]: key["hint"] for one in panel.ok("GET", "/api/keys")["groups"] for key in one["keys"]}
    assert shown["smtp.host"] == "smtp.example.com" and shown["smtp.password"] == "…word"
    assert panel.owner.put("/api/keys/smtp.port", json={"value": "mail"}).status_code == 422
    panel.ok("POST", "/api/keys-check/email", json={"to": "me@example.com"})
    panel.ok("POST", "/api/keys-check/sms", json={"to": "98110 22222"})
    assert [one[:2] for one in outbox] == [("email", "me@example.com"), ("phone", "+919811022222")]
    monkeypatch.setattr(messages, "google_tokens", lambda keys, **fields: (400, {"error": "invalid_grant"}))
    panel.ok("POST", "/api/keys-check/google")
    monkeypatch.setattr(messages, "google_tokens", lambda keys, **fields: (401, {"error": "invalid_client"}))
    assert panel.owner.post("/api/keys-check/google").status_code == 424
    viewer = panel.member("service.keys.view")
    assert viewer.post("/api/keys-check/sms", json={"to": "98110 22222"}).status_code == 403


# ---- What goes out ----


def test_msg91_gets_the_number_the_code_and_the_key(monkeypatch):
    asked = []
    monkeypatch.setattr(messages, "ask", lambda request: (asked.append(request), (200, {"type": "success"}))[1])
    messages.send_sms(["key", "template"], "+919811022222", "012345")
    assert parse_qs(urlparse(asked[0].full_url).query) == {
        "template_id": ["template"], "mobile": ["919811022222"], "otp": ["012345"], "otp_expiry": ["10"]}
    assert asked[0].get_header("Authkey") == "key"
    monkeypatch.setattr(messages, "ask", lambda request: (200, {"type": "error", "message": "Invalid template"}))
    with pytest.raises(messages.NotSent, match="Invalid template"):
        messages.send_sms(["key", "template"], "+919811022222", "012345")


def test_a_password_never_goes_to_a_mail_server_without_encryption(monkeypatch):
    import smtplib

    class Plain:
        def __init__(self, *_, **__): pass
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def starttls(self, context): raise smtplib.SMTPNotSupportedError("no")
        def login(self, *_): raise AssertionError("the password went out")
    monkeypatch.setattr(smtplib, "SMTP", Plain)
    with pytest.raises(messages.NotSent):
        messages.send_email(["h", "587", "u", "p", "a@b.co"], "c@d.co", "s", "t")
