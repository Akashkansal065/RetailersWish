"""Matching supplier bills with the GSTR-2B file."""

import json
from datetime import timedelta
from uuid import uuid4

import pytest

from app.core import today
from app.gstr2b import plain

SHOP, GUPTA, SHAH = "27ABCDE1234F1Z5", "27AAAAA0000A1Z5", "27BBBBB0000B1Z5"
DAY = today().replace(day=1) - timedelta(days=5)  # in the month before
MONTH = str(DAY.replace(day=1))


def invoice(number, taxable, rate=18, day=DAY, **more):
    half = taxable * rate / 200
    return {"inum": number, "dt": f"{day:%d-%m-%Y}", "val": taxable + 2 * half, "rev": "N", "itcavl": "Y", "rsn": "",
            "txval": taxable, "cgst": half, "sgst": half, "igst": 0, "cess": 0, **more}


def note(number, taxable, typ="C", **more):
    one = invoice(number, taxable, **more)
    return {"ntnum": one.pop("inum"), "typ": typ, **one}


def file(b2b=None, day=DAY, gstin=SHOP, **sections):
    def group(entries, name):
        return [{"ctin": who, "trdnm": f"Trader {who[2]}", name: list(rows)} for who, rows in (entries or {}).items()]

    data = {"b2b": group(b2b, "inv")}
    for key, entries in sections.items():
        data[key] = group(entries, "inv" if key == "b2ba" else "nt")
    return json.dumps({"data": {"gstin": gstin, "rtnprd": f"{day:%m%Y}", "version": "1.0", "gendt": "14-12-2026", "docdata": data}})


def upload(shop, text, who=None):
    return (who or shop.owner).post("/api/gst-match/files", content=text.encode())


def found(shop, month=MONTH):
    return shop.ok("GET", f"/api/gst-match?month={month}")


def states(shop):
    return {row["number"]: row["state"] for row in found(shop)["rows"]}


@pytest.fixture
def trade(shop):
    shop.regular_gst(SHOP)
    shop.soap = shop.item("Soap", 11800, 1800)
    shop.gupta = shop.party("supplier", "Gupta", gstin=GUPTA)
    shop.shah = shop.party("supplier", "Shah", gstin=SHAH)

    def buy(ref, rupees, supplier=None, day=DAY):
        body = {"id": str(uuid4()), "supplier_id": supplier or shop.gupta, "supplier_ref": ref, "supplier_date": str(day),
                "lines": [{"item_id": shop.soap["id"], "qty": 1000, "price": rupees * 100, "gst_bp": 1800}],
                "total": rupees * 118}
        shop.ok("POST", "/api/purchases", json=body)
        return body["id"]

    shop.buy = buy
    return shop


def test_numbers_are_compared_without_what_people_leave_out():
    assert plain("INV/0012-26") == plain("inv 12/26") != plain("INV/1226")


def test_each_document_finds_its_place(trade):
    trade.buy("INV/001", 1000)
    trade.buy("A-7", 500)
    trade.buy("typed wrong", 300)
    trade.buy("never reported", 200)
    assert upload(trade, file({GUPTA: [
        invoice("INV-1", 1000), invoice("A7", 600), invoice("B-9", 300), invoice("C-1", 50),
    ], SHAH: [invoice("INV-1", 1000)]})).json() == {"month": MONTH, "gstin": SHOP, "documents": 5}
    now = found(trade)
    by = {(row["gstin"], row["number"]): row["state"] for row in now["rows"]}
    assert by == {(GUPTA, "INV-1"): "matched", (GUPTA, "A7"): "differs", (GUPTA, "B-9"): "likely",
                  (GUPTA, "C-1"): "not_entered", (SHAH, "INV-1"): "not_entered"}
    assert [one["supplier_ref"] for one in now["missing"]] == ["never reported"]
    assert now["missing_tax"] == 3600
    assert now["sums"] == {"claim": 18000, "check": 10800 + 5400 + 900 + 18000, "wait": 0, "cannot": 0}


def test_a_small_rounding_is_no_difference(trade):
    trade.buy("1", 1000)
    upload(trade, file({GUPTA: [invoice("1", 1000, cgst=90.49, sgst=90.49)]}))
    assert states(trade) == {"1": "matched"}


def test_two_bills_alike_wait_for_a_person(trade):
    trade.buy("X1", 300)
    second = trade.buy("X2", 300)
    upload(trade, file({GUPTA: [invoice("Z9", 300)]}))
    row = found(trade)["rows"][0]
    assert row["state"] == "not_entered"
    trade.ok("POST", "/api/gst-match/choices", json=[{"key": row["key"], "choice": "accept", "document_id": second}])
    row = found(trade)["rows"][0]
    assert (row["state"], row["matched_by"], row["ours"]["supplier_ref"], row["place"]) == ("matched", "person", "X2", "claim")
    other = trade.buy("S1", 300, trade.shah)
    refused = trade.owner.post("/api/gst-match/choices", json=[{"key": row["key"], "choice": "open", "document_id": other}])
    assert refused.status_code == 422


def test_choices_move_the_tax(trade):
    upload(trade, file({GUPTA: [invoice("1", 100), invoice("2", 200), invoice("3", 400, itcavl="N", rsn="P"),
                                invoice("4", 800, rev="Y")]}))
    keys = {row["number"]: row["key"] for row in found(trade)["rows"]}
    trade.ok("POST", "/api/gst-match/choices", json=[
        {"key": keys["1"], "choice": "reject", "note": "Not ours"}, {"key": keys["2"], "choice": "accept"}])
    now = found(trade)
    assert now["sums"] == {"claim": 3600, "check": 0, "wait": 1800, "cannot": 7200 + 14400}
    assert {row["number"]: row["choice"]["note"] for row in now["rows"]}["1"] == "Not ours"
    upload(trade, file({GUPTA: [invoice("1", 100)]}))  # The choice stays when the file is downloaded again.
    assert [row["choice"]["choice"] for row in found(trade)["rows"]] == ["reject"]
    assert trade.owner.post("/api/gst-match/choices", json=[{"key": keys["2"], "choice": "accept"}]).status_code == 404


def test_credit_notes_match_goods_that_went_back(trade):
    bill = trade.buy("1", 1000)
    trade.ok("POST", "/api/purchase-notes", json={
        "id": str(uuid4()), "original_id": bill, "change": "less", "note": "Rate", "lines": [{"line": 1, "amount": 10000}], "payments": []})
    upload(trade, file({GUPTA: [invoice("1", 1000)]}, cdnr={GUPTA: [note("CN1", 100), note("CN2", 70)]}))
    now = found(trade)
    assert {row["number"]: (row["kind"], row["state"]) for row in now["rows"]} == {
        "1": ("bill", "matched"), "CN1": ("credit", "matched"), "CN2": ("credit", "not_entered")}
    assert now["sums"]["claim"] == 18000 - 1800


def test_an_amended_bill_replaces_the_first(trade):
    trade.buy("1", 900)
    upload(trade, file({GUPTA: [invoice("1", 1000)]}))
    assert states(trade) == {"1": "differs"}
    later = (DAY + timedelta(days=20))
    upload(trade, file({}, day=later, b2ba={GUPTA: [invoice("1A", 900, oinum="1", oidt=f"{DAY:%d-%m-%Y}")]}))
    assert states(trade) == {}
    assert [row["state"] for row in found(trade, later.replace(day=1))["rows"]] == ["likely"]


def test_a_bill_sent_back_in_full_is_not_missed(trade):
    bill = trade.buy("1", 1000)
    trade.ok("POST", "/api/purchase-returns", json={"id": str(uuid4()), "purchase_id": bill, "lines": [{"line": 1, "qty": 1000}]})
    upload(trade, file({}))
    assert trade.ok("GET", "/api/gst-match")["missing"] == []


def test_taxes_can_be_listed_by_rate(trade):
    one = invoice("1", 0)
    for name in ("txval", "cgst", "sgst", "igst", "cess"):
        del one[name]
    one["items"] = [{"num": 1, "rt": 5, "txval": 100, "cgst": 2.5, "sgst": 2.5}, {"num": 2, "rt": 18, "txval": 100.1, "cgst": 9.01, "sgst": 9.01}]
    upload(trade, file({GUPTA: [one]}))
    row = found(trade)["rows"][0]
    assert (row["taxable"], row["cgst"], row["igst"]) == (20010, 1151, 0)


@pytest.mark.parametrize("text", [
    "", "[]", "{}", "not json", '{"data": {"rtnprd": "132026", "docdata": {}}}',
    '{"data": {"rtnprd": "112026", "docdata": {"b2b": [{"ctin": "x", "inv": [{}]}]}}}', "[" * 100_000,
    '{"data": {"rtnprd": "112026", "gstin": "27ABCDE1234F1Z5", "docsumm": {}}}',
])
def test_other_files_are_refused(trade, text):
    assert upload(trade, text).status_code == 422


def test_the_file_must_be_this_shops(trade):
    assert "29ABCDE1234F1Z5" in upload(trade, file({}, gstin="29ABCDE1234F1Z5")).json()["detail"]


def test_a_long_list_comes_in_several_files(trade):
    upload(trade, file({GUPTA: [invoice("1", 100)]}))
    more = file({GUPTA: [invoice("2", 100)]}).encode()
    for _ in range(2):  # Twice changes nothing.
        trade.ok("POST", "/api/gst-match/files?add=true", content=more)
    assert set(states(trade)) == {"1", "2"} and len(found(trade)["rows"]) == 2
    upload(trade, file({GUPTA: [invoice("3", 100)]}))
    assert set(states(trade)) == {"3"}


def test_who_may_match(trade, other_shop):
    upload(trade, file({GUPTA: [invoice("1", 100)]}))
    for name, role, looks, uploads in (("maya", "Manager", 403, 403), ("asha", "Accountant", 200, 201)):
        trade.add(name, role)
        person = trade.sign_in(name)
        assert person.get("/api/gst-match").status_code == looks
        assert upload(trade, file({}), person).status_code == uploads
    assert other_shop.ok("GET", "/api/gst-match")["months"] == []
