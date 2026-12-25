"""Points by member level, entries that repeat, costs that stores share, and the fingerprint device."""

from datetime import date, datetime, timedelta
from uuid import uuid4

from test_connections import job
from test_several_gstins import books
from test_stores import at

from app import accounts, money
from app.core import IST, today
from app.punches import moment_of, punches

PERIOD = f"start={today()}&end={today()}"


def new_id():
    return str(uuid4())


def test_gold_gets_double_points(shop):
    shop.ok("PATCH", "/api/business", json={"point_spend": 10000, "point_value": 100})
    gold = new_id()
    shop.ok("POST", "/api/member-levels", json={"id": gold, "name": "Gold", "months": 12, "points_percent": 250})
    soap = shop.item("Soap", 30000)
    meena, ravi = shop.party("customer", "Meena"), shop.party("customer", "Ravi")
    shop.ok("PATCH", f"/api/customers/{meena}", json={"level_id": gold})
    shop.sell((soap, 1000), party=meena)
    shop.sell((soap, 1000), party=ravi)
    assert [shop.ok("GET", f"/api/customers/{one}/points")[0]["points"] for one in (meena, ravi)] == [7, 3]  # 7.5 is 7
    assert shop.ok("GET", f"/api/counter-data?code={shop.counter}")["levels"][0]["points_percent"] == 250
    shop.ok("PATCH", f"/api/member-levels/{gold}", json={"points_percent": 0})
    shop.sell((soap, 1000), party=meena)
    assert len(shop.ok("GET", f"/api/customers/{meena}/points")) == 1


def test_entries_that_repeat(shop):
    body = {"id": new_id(), "note": "Loan of the van", "day": today().day,
            "lines": [{"account": "loans", "amount": 90000}, {"account": "interest", "amount": 10000}, {"account": "bank", "amount": -100000}]}
    assert shop.owner.post("/api/repeating-journals", json=body | {"lines": body["lines"][:2]}).status_code == 422
    assert shop.owner.post("/api/repeating-journals", json=body | {"lines": [{"account": "customers", "amount": 1}, {"account": "bank", "amount": -1}]}).status_code == 422
    for _ in range(2):
        shop.ok("POST", "/api/repeating-journals", json=body)
    for expected in (1, 0):
        with job(shop) as caller:
            assert accounts.enter_journals(caller) == expected
    assert (books(shop)["loans"], books(shop)["bank"]) == (90000, -100000)
    [one] = shop.ok("GET", "/api/repeating-journals")
    assert one["next_on"] > str(today()) and one["lines"][0]["name"] == "Loans taken"
    shop.ok("POST", f"/api/repeating-journals/{body['id']}/stop")
    assert shop.ok("GET", "/api/repeating-journals") == []


def test_an_entry_that_cannot_be_made_stops(shop):
    van = new_id()
    shop.ok("POST", "/api/accounts", json={"id": van, "name": "Van", "group": "expense"})
    shop.ok("POST", "/api/repeating-journals", json={
        "id": new_id(), "note": "Van", "day": today().day, "lines": [{"account": van, "amount": 500}, {"account": "bank", "amount": -500}]})
    shop.ok("PATCH", f"/api/accounts/{van}", json={"active": False})
    with job(shop) as caller:
        accounts.enter_journals(caller)
    [one] = shop.ok("GET", "/api/repeating-journals")
    assert not one["active"] and "Van cannot be used" in one["problem"]
    assert "bank" not in books(shop)


def test_stores_share_the_rent(shop):
    first = shop.ok("GET", "/api/me")["stores"][0]["id"]
    second = shop.ok("POST", "/api/stores", json={"name": "Station Road"})["id"]
    rent = {"id": new_id(), "method": "bank", "amount": 100000, "category": "Rent",
            "shares": [{"store_id": first, "amount": 70000}, {"store_id": second, "amount": 30000}]}
    assert shop.owner.post("/api/expenses", json=rent | {"amount": 90000}, **at(first)).status_code == 422
    assert shop.owner.post("/api/expenses", json=rent | {"shares": rent["shares"][:1] * 2, "amount": 140000}, **at(first)).status_code == 422
    shop.ok("POST", "/api/expenses", json=rent, **at(first))

    def costs():
        return {row["id"]: sum(one["amount"] for one in row["expenses"]) for row in shop.ok("GET", f"/api/reports/stores?{PERIOD}")}
    assert costs() == {first: 70000, second: 30000}
    [listed] = shop.ok("GET", f"/api/expenses?{PERIOD}", **at(first))
    assert [one["amount"] for one in listed["shares"]] == [70000, 30000] or [one["amount"] for one in listed["shares"]] == [30000, 70000]
    shop.ok("POST", f"/api/expenses/{rent['id']}/cancel", **at(first))
    assert costs() == {first: 0, second: 0}
    # The same every month.
    shop.ok("POST", "/api/repeating-expenses", json=rent | {"id": new_id(), "day": today().day}, **at(first))
    with job(shop) as caller:
        money.enter_repeating(caller)
    assert costs() == {first: 70000, second: 30000}


def test_the_ways_that_devices_write_times():
    moment = datetime(2026, 12, 5, 9, 1, 33, tzinfo=IST)
    assert moment_of(["1", "2026-12-05 09:01:33", "1", "0"]) == moment
    assert moment_of(["1", "Ravi", "05/12/2026", "09:01:33"]) == moment
    assert moment_of([1, datetime(2026, 12, 5), "9:01:33 AM"]) == moment
    assert moment_of([1, datetime(2026, 12, 5, 21, 1, 33)]) == moment.replace(hour=21)
    assert moment_of(["1", "05-12-2026 09:01:33 PM"]) == moment.replace(hour=21)
    assert moment_of(["AC-No.", "Name", "Time"]) is None
    assert punches(b"Name,AC-No.,Time\nRavi,007,05-12-2026 09:01\n") == [("7", moment.replace(second=0))]


def test_attendance_from_the_device(shop):
    store = shop.ok("GET", "/api/me")["stores"][0]["id"]
    day = today() - timedelta(days=1)
    ravi, mina = new_id(), new_id()
    shop.ok("POST", "/api/employees", json={"id": ravi, "name": "Ravi", "store_id": store, "joined": "2026-01-01", "device_number": "7"})
    shop.ok("POST", "/api/employees", json={
        "id": mina, "name": "Mina", "store_id": store, "joined": "2026-01-01", "device_number": "8", "weekly_off": day.weekday()})
    assert shop.owner.patch(f"/api/employees/{mina}", json={"device_number": "7"}).status_code == 409
    log = "".join(f"{number:>9}\t{day} {time}\t1\t0\t1\t0\r\n" for number, time in (
        (7, "09:02:00"), (7, "09:02:40"), (7, "18:30:00"), (8, "10:00:00"), (9, "09:00:00")))
    done = shop.ok("POST", "/api/attendance/device-file", content=log.encode())
    assert (done["days"], done["marked"], done["unknown"]) == (2, 1, ["9"])
    assert shop.ok("POST", "/api/attendance/device-file", content=log.encode())["marked"] == 0
    month = shop.ok("GET", f"/api/attendance?month={day:%Y-%m}")
    assert [(row["employee_id"], row["status"]) for row in month["marks"]] == [(ravi, "present")]
    times = {row["employee_id"]: (row["came"], row["went"]) for row in month["clock"]}
    assert datetime.fromisoformat(times[ravi][0]).astimezone(IST).hour == 9
    assert datetime.fromisoformat(times[ravi][1]).astimezone(IST).hour == 18
    assert times[mina][1] is None
    # What a person marked stays.
    shop.ok("POST", "/api/attendance", json={"day": str(day), "marks": [{"employee_id": ravi, "status": "half"}]})
    shop.ok("POST", "/api/attendance/device-file", content=log.encode())
    assert shop.ok("GET", f"/api/attendance?month={day:%Y-%m}")["marks"][0]["status"] == "half"
    assert shop.owner.post("/api/attendance/device-file", content=b"hello,world\n").status_code == 422
    assert date.fromisoformat(done["last"]) == day
