"""The list of packed goods that all shops share."""

import os

import pytest
from conftest import Shop

from app.products import learn, printed

SOAP = "8901030865275"


def test_printed_barcodes():
    assert printed(SOAP) and printed("96385074") and printed("036000291452")
    assert not any(printed(code) for code in ("8901030865270", "2000000000015", "00000000", "1234", "89010308652x8", ""))


@pytest.fixture
def three(server, admin):
    admin.execute("DELETE FROM products WHERE barcode = %s", (SOAP,))
    yield [Shop(server) for _ in range(3)]
    admin.execute("UPDATE items SET barcode = NULL WHERE barcode = %s", (SOAP,))  # Others may use this barcode.
    admin.execute("DELETE FROM products WHERE barcode = %s", (SOAP,))


def test_shops_teach_each_other_what_is_on_a_pack(three, shop):
    first, second, third = three
    first.regular_gst()
    learned = lambda: learn(os.environ["ADMIN_DATABASE_URL"])
    first.item("Lux Soap 100g", 3500, 1800, barcode=SOAP, hsn="3401", mrp=4000, cost=2900)
    second.item("LUX SOAP 100 G", 3600, barcode=SOAP, mrp=4000)
    learned()
    assert shop.ok("GET", f"/api/products/{SOAP}") is None  # Two shops are not enough.
    third.item("Old soap of Ramesh", 3000, barcode=SOAP, hsn="3401")
    third.ok("PATCH", "/api/business", json={"share_products": False})
    learned()
    assert shop.ok("GET", f"/api/products/{SOAP}") is None  # The third keeps its goods to itself.
    third.ok("PATCH", "/api/business", json={"share_products": True})
    learned()
    found = shop.ok("GET", f"/api/products/{SOAP}")
    assert found["name"].upper().replace(" ", "") == "LUXSOAP100G"
    assert found | {"hsn": "3401", "gst_bp": 1800, "mrp": 4000} == found and "3500" not in str(found) and "2900" not in str(found)


def test_the_team_uploads_a_list(three, panel, shop):
    data = f"Barcode,Product Name,Brands,HSN,GST,MRP\n{SOAP},Lux Soap 100 g,Lux,3401,18%,45\n123,No barcode,,,,\n{SOAP[:-1]}9,Wrong digit,,,,\n".encode()
    assert panel.ok("POST", "/api/products/import", content=data) == {"good": 1, "left_out": 2, "saved": False}
    panel.ok("POST", "/api/products/import?save=true", content=data)
    assert shop.ok("GET", f"/api/products/{SOAP}") == {"name": "Lux Soap 100 g", "brand": "Lux", "unit": "PCS", "hsn": "3401", "gst_bp": 1800, "mrp": 4500}
    assert panel.ok("GET", "/api/products?search=lux")["rows"][0]["source"] == "team"
    viewer = panel.member("service.products.view")
    assert viewer.post("/api/products/import", content=data).status_code == 403
    panel.ok("DELETE", f"/api/products/{SOAP}")
    assert shop.ok("GET", f"/api/products/{SOAP}") is None
