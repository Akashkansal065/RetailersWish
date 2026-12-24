"""Medical stores: loose tablets, prescriptions, the registers and refills."""

from datetime import timedelta
from uuid import uuid4

from test_batches import MONTH, YEAR, batches, buy, give_back

from app.core import today

DAY = str(today())
RX = {"patient": "Ravi Kumar", "patient_address": "Pune", "doctor": "Dr Mehta", "doctor_reg": "MH-1"}


def medical(shop, **more):
    shop.ok("PATCH", "/api/business", json={"medical": True, **more})


def flags(shop, bill):
    return shop.ok("GET", f"/api/bills/{bill['id']}")["flags"]


def test_loose_tablets_leave_whole_tablets_behind(shop):
    strip = shop.item("Paracetamol", 4550, pack=15, tracks_batches=True)
    buy(shop, (strip, 2000, {"batch": {"number": "A", "expires": MONTH}}),
        (strip, 1000, {"batch": {"number": "B", "expires": YEAR}}))
    one = 1000 // 15
    bills = [shop.sell((strip, one)) for _ in range(15)]
    assert batches(shop) == {"A": 1000, "B": 1000}  # Fifteen tablets are exactly a strip.
    for _ in range(15):
        shop.sell((strip, one))
    assert batches(shop) == {"B": 1000}  # Nothing of the first batch is left over.
    shop.ok("POST", "/api/returns", json={
        "id": str(uuid4()), "bill_id": bills[0]["id"], "lines": [{"line": 1, "qty": one}],
        "refunds": [{"method": "cash", "amount": 300}]})
    assert batches(shop) == {"A": 67, "B": 1000}
    shop.sell((strip, 1000 + one))
    assert batches(shop) == {}
    assert shop.stock()["Paracetamol"] == 0


def test_two_lines_of_one_item_keep_their_own_batches(shop):
    pill = shop.item("Pill", 1000, tracks_batches=True)
    buy(shop, (pill, 5000, {"batch": {"number": "A", "expires": MONTH}}),
        (pill, 5000, {"batch": {"number": "B", "expires": YEAR}}))
    ids = {row["number"]: row["id"] for row in shop.ok("GET", "/api/batches")}
    bill = shop.bill((pill, 1000), (pill, 2000))
    bill["lines"][0]["batch_id"], bill["lines"][1]["batch_id"] = ids["B"], ids["A"]
    assert shop.send(bill) == ["saved"]
    lines = shop.ok("GET", f"/api/bills/{bill['id']}")["lines"]
    assert [line["batch"] for line in lines] == ["B", "A"]
    assert lines[1]["batches"][0]["expires"] == MONTH
    shop.ok("POST", "/api/returns", json={
        "id": str(uuid4()), "bill_id": bill["id"], "lines": [{"line": 1, "qty": 1000}],
        "refunds": [{"method": "cash", "amount": 1000}]})
    assert batches(shop) == {"A": 3000, "B": 5000}


def test_prescription_rules(shop):
    medical(shop)
    h1 = shop.item("Cefixime", 10000, schedule="H1", brand="Cipla", tracks_batches=True)
    h = shop.item("Amlodipine", 5000, schedule="h ")  # As people type it in Excel.
    plain = shop.item("Bandage", 2000)
    buy(shop, (h1, 5000, {"batch": {"number": "C1", "expires": YEAR}}))
    missing = ["The doctor and patient are missing"]
    assert flags(shop, shop.sell((plain, 1000))) == []
    assert flags(shop, shop.sell((h, 1000))) == missing
    good = shop.sell((h1, 2000), (plain, 1000), rx=RX)
    assert flags(shop, good) == []
    assert shop.ok("GET", f"/api/bills/{good['id']}")["rx"]["doctor"] == "Dr Mehta"
    medical(shop, rx_ask="H1")
    assert flags(shop, shop.sell((h, 1000))) == []
    assert flags(shop, shop.sell((h1, 1000))) == missing
    # A chemist buys on a licence.
    chemist = shop.party("customer", "City Medical", wholesale=True)
    assert flags(shop, shop.sell((h1, 1000), party=chemist)) == ["The buyer's drug licence is not entered"]
    shop.ok("PATCH", f"/api/customers/{chemist}", json={"drug_licence": "20B-123"})
    assert flags(shop, shop.sell((h1, 1000), party=chemist)) == []

    give_back(shop, good, 1000)
    # A later change of the item does not empty the register.
    shop.ok("PATCH", f"/api/items/{h1['id']}", json={"schedule": ""})
    path = f"/api/medical/register?start={DAY}&end={DAY}"
    rows = shop.ok("GET", path)
    first = rows[0]
    assert (first["name"], first["patient"], first["qty"], first["returned"]) == ("Cefixime", "Ravi Kumar", 2000, 1000)
    assert (first["batches"], first["expires"], first["brand"]) == ("C1", YEAR, "Cipla")
    assert len(rows) == 4 and len(shop.ok("GET", path + "&schedule=all")) == 6
    doctor = shop.ok("GET", f"/api/medical/doctors?start={DAY}&end={DAY}")[0]
    assert (doctor["doctor"], doctor["bills"], doctor["patients"]) == ("Dr Mehta", 1, 1)


def test_a_shop_without_medicines_is_left_alone(shop):
    item = shop.item("Odd", 1000, schedule="H")
    assert flags(shop, shop.sell((item, 1000))) == []


def test_refills(shop, other_shop):
    medical(shop)
    pill = shop.item("Metformin", 1000)
    near = {**RX, "phone": "98110 22222", "refill_on": str(today() + timedelta(days=5))}
    soon = shop.sell((pill, 1000), rx={**near, "refill_ok": True})
    shop.sell((pill, 1000), rx=near)  # The patient did not agree to a reminder.
    shop.sell((pill, 1000), rx={**near, "refill_ok": True, "refill_on": str(today() + timedelta(days=20))})
    found = shop.ok("GET", "/api/medical/refills")
    assert [(row["id"], row["medicines"]) for row in found] == [(soon["id"], "Metformin")]
    path = f"/api/medical/refills/{soon['id']}/done"
    assert other_shop.owner.post(path).status_code == 404
    shop.ok("POST", path)
    shop.ok("POST", path)
    assert shop.ok("GET", "/api/medical/refills") == []


def test_a_patient_can_stop_the_reminders(shop):
    medical(shop)
    pill = shop.item("Metformin", 1000)
    rx = {**RX, "phone": "+91 98110-22222", "refill_ok": True, "refill_on": str(today())}
    shop.sell((pill, 1000), rx=rx)
    shop.sell((pill, 1000), rx={**rx, "phone": "98110 33333"})
    shop.ok("POST", "/api/medical/refill-stops", json={"phone": "9811022222"})
    assert [row["phone"] for row in shop.ok("GET", "/api/medical/refills")] == ["98110 33333"]
    shop.sell((pill, 1000), rx=rx)  # They agreed again.
    assert len(shop.ok("GET", "/api/medical/refills")) == 2


def test_what_the_counter_gets(shop):
    medical(shop)
    store = shop.ok("GET", "/api/stores")[0]["id"]
    shop.ok("PATCH", f"/api/stores/{store}", json={"drug_licence": "20-1, 21-1", "pharmacist": "S Rao"})
    pill = shop.item("Pill", 1000, salt="Metformin 500 mg", pack=10, rack="A3")
    bill = shop.sell((pill, 1000), rx=RX)
    data = shop.ok("GET", f"/api/counter-data?code={bill['counter']}")
    assert data["business"]["medical"] and data["store"]["drug_licence"] == "20-1, 21-1"
    assert data["doctors"] == [{"doctor": "Dr Mehta", "doctor_reg": "MH-1", "doctor_address": ""}]
    assert (data["items"][0]["salt"], data["items"][0]["pack"]) == ("Metformin 500 mg", 10)


def test_prescription_medicines_stay_off_the_online_page(shop):
    shop.ok("PATCH", "/api/business", json={"online": "all"})
    shop.item("Bandage", 1000)
    shop.item("Cefixime", 1000, schedule="H1")
    assert [i["name"] for i in shop.ok("GET", f"/api/shop/{shop.code}")["items"]] == ["Bandage"]


def test_expired_goods_show_who_sold_them(shop):
    pill = shop.item("Pill", 1000, tracks_batches=True)
    bought = buy(shop, (pill, 5000, {"batch": {"number": "A", "expires": MONTH}}))
    row = shop.ok("GET", "/api/batches")[0]
    assert (row["supplier"], row["purchase_id"]) == ("Gupta", bought["id"])
