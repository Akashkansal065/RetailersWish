"""Sizes and colours that share a style."""

from uuid import uuid4


def variant(size, colour, **more):
    return {"id": str(uuid4()), "name": f"Polo {size} {colour}", "style": "Polo", "size": size,
            "colour": colour, "price": 50000, "category": "Shirts", **more}


def test_sizes_and_colours_are_items_of_one_style(shop):
    grid = [variant(size, colour, opening=2000) for size in "SML" for colour in ("Red", "Blue")]
    shop.ok("POST", "/api/items/many", json={"items": grid})
    shop.ok("POST", "/api/items/many", json={"items": grid})
    assert shop.stock() == {item["name"]: 2000 for item in grid}
    shop.ok("PATCH", "/api/styles", json={"style": "polo", "price": 60000})
    assert {row["price"] for row in shop.ok("GET", "/api/items")} == {60000}
    red = next(item for item in shop.ok("GET", "/api/items") if item["name"] == "Polo M Red")
    shop.sell((red, 1000))
    for by, label in (("style", "Polo"), ("category", "Shirts")):
        for report in ("sales", "profit"):
            rows = shop.ok("GET", f"/api/reports/{report}?start=2026-04-01&end=2027-03-31&by={by}")
            assert [row["label"] for row in rows] == [label]


def test_all_or_nothing(shop):
    shop.ok("POST", "/api/items/many", json={"items": [variant("M", "Red")]})
    again = [variant("L", "Red"), variant("M", "red", name="Another name")]
    refused = shop.owner.post("/api/items/many", json={"items": again})
    assert refused.status_code == 409 and "Another name" in refused.json()["detail"]
    assert len(shop.ok("GET", "/api/items")) == 1
    loose = {"items": [variant("M", "Red", name="No style", style="")]}
    assert shop.owner.post("/api/items/many", json=loose).status_code == 422
    assert shop.owner.patch("/api/styles", json={"style": "Kurta", "price": 1}).status_code == 404


def test_import_with_sizes(shop):
    data = "Name,Price,Style,Size,Color,Brand\nPolo M,500,Polo,M,,Zed\nPolo L,500,Polo,L,,Zed\n"
    result = shop.ok("POST", "/api/items/import?save=true", content=data)
    assert result["saved"] and result["new"] == 2
    assert {(i["style"], i["size"], i["brand"]) for i in shop.ok("GET", "/api/items")} == {
        ("Polo", "M", "Zed"), ("Polo", "L", "Zed")}
