import io
from uuid import uuid4

import pytest
from openpyxl import Workbook

from app.items import ean13


def sheet(*rows):
    book, data = Workbook(), io.BytesIO()
    for row in rows:
        book.active.append(row)
    book.save(data)
    return data.getvalue()


def load(shop, data, save=True):
    return shop.owner.post(f"/api/items/import?save={str(save).lower()}", content=data)


HEAD = ["Name", "Barcode", "HSN", "GST %", "Selling price", "Cost price", "Opening stock"]


def test_import_from_excel(shop):
    data = sheet(
        HEAD, ["Milk", 8900000000011, 401, 5, 32.5, 30, 12], [None] * 7, ["Rice", None, "1006", 5, 64, None, 25.75]
    )
    check = load(shop, data, save=False).json()
    assert (check["new"], check["saved"], shop.ok("GET", "/api/items")) == (2, False, [])
    assert load(shop, data).json()["saved"]
    milk, rice = shop.ok("GET", "/api/items")
    assert (milk["barcode"], milk["hsn"], milk["price"], milk["stock"]) == (
        "8900000000011", "0401", 3250, 12_000)
    assert (rice["gst_bp"], rice["cost"], rice["stock"]) == (500, None, 25_750)

    again = sheet(["Name", "Barcode", "Selling price", "Opening stock"], ["Milk 500 ml", "8900000000011", 34, 99])
    assert load(shop, again).json()["changed"] == 1
    milk = next(i for i in shop.ok("GET", "/api/items") if i["name"] == "Milk 500 ml")
    assert (milk["price"], milk["cost"], milk["stock"]) == (3400, 3000, 12_000)


def test_import_from_csv(shop):
    assert load(shop, "Name,Selling price\nघी,\"1,250.50\"\n".encode("utf-8-sig")).json()["saved"]
    assert shop.ok("GET", "/api/items")[0]["price"] == 125050


def test_one_bad_row_stops_the_whole_import(shop):
    reply = load(shop, sheet(
        HEAD, ["Good", None, None, 5, 10, None, None], ["Bad", None, None, 5, "ten", None, None],
        ["good", None, None, 5, 11, None, None], ["Worse", None, "12", 5, 1, None, None],
        ["Fine", None, None, 5, 1.005, None, None],
    )).json()
    assert [e["row"] for e in reply["errors"]] == [3, 4, 5, 6] and not reply["saved"]
    assert shop.ok("GET", "/api/items") == []


@pytest.mark.parametrize("data", [b"", b"PK\x03\x04 broken", b"\xff\xfe\x00", b"Colour\nred\n"])
def test_unreadable_files(shop, data):
    assert load(shop, data).status_code == 422


def test_file_size_limit(shop):
    assert load(shop, b"x" * 5_000_001).status_code == 413


def test_barcodes_are_valid_and_unique(shop):
    assert ean13(1) == "2000000000015"  # Worked out by hand: 2 + 3 x 1 = 5, so 5 more.
    soap, rice = shop.item("Soap"), shop.item("Rice", barcode="8900000000011")
    shop.item("Clash", barcode=ean13(1))
    made = {
        row["id"]: row["barcode"]
        for row in shop.ok("POST", "/api/items/barcodes", json={"item_ids": [soap["id"], rice["id"]]})
    }
    assert made == {soap["id"]: ean13(2), rice["id"]: "8900000000011"}
    again = shop.ok("POST", "/api/items/barcodes", json={"item_ids": [soap["id"]]})
    assert again[0]["barcode"] == ean13(2)


def test_an_empty_barcode_is_the_same_as_none(shop):
    for name, barcode in (("Rice", None), ("Dal", " ")):
        shop.ok("POST", "/api/items", json={"name": name, "price": 100, "barcode": barcode})
    assert [item["barcode"] for item in shop.ok("GET", "/api/items")] == [None, None]


def test_names_and_barcodes_do_not_repeat(shop):
    shop.item("Soap", barcode="123")
    for clash in ({"name": "soap"}, {"name": "Other", "barcode": "123 "}):
        body = {"id": str(uuid4()), "price": 1, **clash}
        assert shop.owner.post("/api/items", json=body).status_code == 409


def test_stock_corrections(shop):
    soap = shop.item("Soap", opening=5000)
    correct = {"id": str(uuid4()), "item_id": soap["id"], "counted": 4000, "reason": "Damaged"}
    for _ in range(2):
        shop.ok("POST", "/api/stock/corrections", json=correct)
    shop.ok("POST", "/api/stock/corrections", json={
        "id": str(uuid4()), "item_id": soap["id"], "change": -500, "reason": "Sample"})
    assert shop.stock() == {"Soap": 3500}
    moves = shop.ok("GET", f"/api/stock/moves?item_id={soap['id']}")
    assert [m["qty"] for m in moves] == [-500, -1000, 5000]
    both = correct | {"id": str(uuid4()), "change": 1}
    assert shop.owner.post("/api/stock/corrections", json=both).status_code == 422
