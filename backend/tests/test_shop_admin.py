"""The owner's own admin area: people, sign-ins, questions to support."""

from uuid import uuid4

from conftest import PASSWORD
from fastapi import FastAPI
from fastapi.testclient import TestClient


def test_removed_people_disappear_and_their_name_is_free(shop):
    ravi = shop.add("ravi")
    browser = shop.sign_in("ravi")
    shop.ok("DELETE", f"/api/users/{ravi}")
    assert browser.get("/api/me").status_code == 401
    assert shop.try_sign_in("ravi")[1].status_code == 401
    assert [u["username"] for u in shop.ok("GET", "/api/users")] == ["anita"]
    assert shop.owner.patch(f"/api/users/{ravi}", json={"active": True}).status_code == 404
    assert shop.add("ravi") != ravi


def test_nobody_removes_themselves_or_someone_senior(shop):
    anita = shop.ok("GET", "/api/me")["id"]
    assert shop.owner.delete(f"/api/users/{anita}").status_code == 409
    shop.add("maya", "Manager")
    assert shop.sign_in("maya").delete(f"/api/users/{anita}").status_code == 403


def test_the_owner_sees_sign_ins_and_can_end_them(shop):
    shop.add("ravi")
    phone = shop.sign_in("ravi")
    shop.try_sign_in("ravi", "wrong password")
    latest = shop.ok("GET", "/api/sign-ins")
    assert [(i["name"], i["ok"]) for i in latest[:2]] == [("Ravi", False), ("Ravi", True)]
    devices = shop.ok("GET", "/api/sessions")
    assert [d["name"] for d in devices if d["mine"]] == ["Anita"]
    assert "token_hash" not in devices[0]
    his = next(d for d in devices if d["name"] == "Ravi")
    shop.ok("DELETE", f"/api/sessions/{his['id']}")
    assert phone.get("/api/me").status_code == 401


def test_sign_ins_of_another_shop_stay_hidden(shop, other_shop):
    theirs = other_shop.ok("GET", "/api/sessions")[0]["id"]
    assert shop.owner.delete(f"/api/sessions/{theirs}").status_code == 404


def test_questions_to_support(shop, panel):
    shop.add("ravi")
    shop.add("meena")
    ravi, meena = shop.sign_in("ravi"), shop.sign_in("meena")
    question = {"id": str(uuid4()), "subject": "Printer", "text": "It prints nothing"}
    for _ in range(2):  # A repeat after a lost reply changes nothing.
        assert ravi.post("/api/help", json=question).status_code == 204
    path = f"/api/help/{question['id']}"
    assert meena.get("/api/help").json() == [] and meena.get(path).status_code == 404
    assert shop.owner.get(path).status_code == 200  # The owner sees everyone's.

    panel.ok("POST", f"/api/questions/{question['id']}", json={"text": "Is it switched on?"})
    seen = ravi.get(path).json()
    assert seen["state"] == "answered"
    assert [(m["by"], m["text"]) for m in seen["messages"]] == [
        ("Ravi", "It prints nothing"), (None, "Is it switched on?")]
    assert ravi.post(path, json={"text": "No"}).status_code == 204
    assert question["id"] in [q["id"] for q in panel.ok("GET", "/api/questions")]
    assert ravi.post(f"{path}/close").status_code == 204
    assert question["id"] not in [q["id"] for q in panel.ok("GET", "/api/questions")]


def test_problems_reach_the_panel_with_a_reference(shop, panel):
    probe = FastAPI()
    probe.state.pool = shop.app.state.pool
    probe.add_exception_handler(Exception, shop.app.exception_handlers[Exception])
    from app.core import SignedIn

    name = f"Broken{uuid4().hex[:6]}"

    @probe.get("/break")
    def broken(caller: SignedIn):
        raise type(name, (Exception,), {})("no such thing\nDETAIL: " + "98110" * 2)

    browser = TestClient(probe, cookies=dict(shop.owner.cookies), raise_server_exceptions=False)
    replies = [browser.get("/break") for _ in range(2)]
    assert replies[0].status_code == 500
    reference = replies[0].json()["detail"].split()[-1].rstrip(".")
    mine = [p for p in panel.ok("GET", "/api/problems") if name in p["message"]]
    assert len(mine) == 1 and (mine[0]["times"], mine[0]["shops"]) == (2, 1)
    assert panel.ok("GET", f"/api/problems?reference={reference}")[0]["kind"] == mine[0]["kind"]
    details = panel.ok("GET", f"/api/problems/{mine[0]['kind']}")
    assert details[0]["person"] == "Anita" and "9811098110" not in str(details)

    panel.ok("POST", f"/api/problems/{mine[0]['kind']}/solve")
    assert mine[0]["kind"] not in [p["kind"] for p in panel.ok("GET", "/api/problems")]
    browser.get("/break")
    assert mine[0]["kind"] in [p["kind"] for p in panel.ok("GET", "/api/problems")]


def test_one_shop_cannot_flood_the_list_of_problems(shop, admin):
    for number in range(103):
        assert shop.owner.post("/api/screen-problem", json={"place": "x", "message": f"{number}"}).status_code == 200
    business = shop.ok("GET", "/api/me")["business_id"]
    assert admin.execute("SELECT count(*) FROM error_log WHERE business_id = %s", (business,)).fetchone()[0] == 100


def test_password_from_support_has_to_be_changed(shop, panel):
    ravi = shop.add("ravi")
    given = panel.ok("POST", f"/api/users/{ravi}/password", json={})["password"]
    assert shop.try_sign_in("ravi", PASSWORD)[1].status_code == 401
    browser = shop.sign_in("ravi", given)
    assert browser.get("/api/me").json()["new_password_due"]
    assert browser.post("/api/me/password", json={"current": given, "new": "my own password"}).status_code == 204
    assert not browser.get("/api/me").json()["new_password_due"]
    assert shop.ok("GET", "/api/changes?limit=5")[1]["by"] == "RetailersWish support"
