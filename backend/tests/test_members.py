"""Members, birthdays, customers who stay away, and instalments."""

from datetime import date, timedelta
from uuid import uuid4

import pytest

from app.core import today
from app.instalments import shares
from app.members import months_after


def customer(shop, party):
    return next(c for c in shop.ok("GET", "/api/customers") if c["id"] == party)


def test_months():
    assert months_after(date(2027, 1, 31), 1) == date(2027, 2, 28)
    assert months_after(date(2026, 12, 24), 12) == date(2027, 12, 24)
    assert shares(100000, 3) == [33400, 33300, 33300]


def test_a_paid_membership_brings_its_offers(shop):
    card, soap = shop.item("Gold card", 50000, is_service=True), shop.item("Soap", 10000)
    level, offer = str(uuid4()), str(uuid4())
    assert shop.owner.post("/api/member-levels", json={"id": level, "name": "Gold", "item_id": soap["id"]}).status_code == 422
    shop.ok("POST", "/api/member-levels", json={"id": level, "name": "Gold", "months": 6, "item_id": card["id"]})
    shop.ok("POST", "/api/offers", json={"id": offer, "name": "Gold 10%", "kind": "percent", "value": 1000,
                                         "starts": str(today()), "level_id": level})
    meena = shop.party("customer", "Meena")

    def flags():
        bill = shop.sell((soap, 1000, 1000), party=meena, offers=[{"id": offer, "amount": 1000}])
        return shop.ok("GET", f"/api/bills/{bill['id']}")["flags"]

    assert flags() == ["Offers differ from the current ones"]
    shop.sell((card, 1000), party=meena)
    assert customer(shop, meena)["member_until"] == str(months_after(today(), 6))
    assert flags() == []
    shop.sell((card, 1000), party=meena)  # Renewing early loses nothing.
    assert customer(shop, meena)["member_until"] == str(months_after(months_after(today(), 6), 6))
    shop.ok("PATCH", f"/api/customers/{meena}", json={"member_until": str(today() - timedelta(days=1))})
    assert flags() == ["Offers differ from the current ones"]


def test_only_people_who_agreed_are_written_to(shop):
    day = today() + timedelta(days=2)
    meena = shop.party("customer", "Meena", phone="9811022222", birthday=f"{day:%m-%d}")
    assert shop.ok("GET", "/api/keep-in-touch")["birthdays"] == []
    shop.ok("POST", f"/api/customers/{meena}/consent", json={"given": True, "how": "in_person", "adult": True})
    assert [b["name"] for b in shop.ok("GET", "/api/keep-in-touch")["birthdays"]] == ["Meena"]
    shop.ok("POST", f"/api/keep-in-touch/{meena}", json={"kind": "birthday"})
    assert shop.ok("GET", "/api/keep-in-touch")["birthdays"] == []
    bad = {"id": str(uuid4()), "name": "X", "birthday": "02-30"}
    assert shop.owner.post("/api/customers", json=bad).status_code == 422


def test_instalments(shop, admin):
    meena = shop.party("customer", "Meena", opening=100000)
    plan = {"id": str(uuid4()), "party_id": meena, "total": 90000, "count": 3, "first_due": str(today())}
    shop.ok("POST", "/api/instalments", json=plan)
    shop.ok("POST", "/api/instalments", json=plan)
    more = {**plan, "id": str(uuid4()), "total": 20000}
    assert shop.owner.post("/api/instalments", json=more).status_code == 409  # Only 100 is left.
    row, = shop.ok("GET", "/api/instalments")
    assert (row["paid"], row["overdue"], row["next_due"], len(row["instalments"])) == (0, 0, str(today()), 3)
    pay = {"id": str(uuid4()), "method": "upi", "amount": 30000}
    shop.ok("POST", f"/api/instalments/{plan['id']}/payments", json=pay)
    shop.ok("POST", f"/api/instalments/{plan['id']}/payments", json=pay)
    row, = shop.ok("GET", "/api/instalments")
    assert (row["paid"], row["next_due"]) == (30000, str(months_after(today(), 1)))
    assert shop.balance("customer", meena) == 70000
    shop.ok("POST", f"/api/customers/{meena}/payments/{pay['id']}/cancel")
    assert shop.ok("GET", "/api/instalments")[0]["paid"] == 0
    with admin.transaction():
        admin.execute("ALTER TABLE instalments DISABLE TRIGGER USER")
        admin.execute("UPDATE instalments SET due = due - 20 WHERE plan_id = %s", (plan["id"],))
        admin.execute("ALTER TABLE instalments ENABLE TRIGGER USER")
    due = shop.ok("GET", "/api/reports/dues")[0]
    assert (due["overdue"], due["balance"]) == (30000, 100000)
    shop.ok("POST", f"/api/instalments/{plan['id']}/end")
    assert shop.ok("GET", "/api/instalments") == []


@pytest.mark.parametrize("days", [None, 0])
def test_a_plan_is_not_overdue_before_its_dates(shop, days):
    meena = shop.party("customer", "Meena", opening=90000, credit_days=days)
    shop.ok("POST", "/api/instalments", json={
        "id": str(uuid4()), "party_id": meena, "total": 90000, "count": 3, "first_due": str(today())})
    assert shop.ok("GET", "/api/reports/dues")[0]["overdue"] == 0


def test_interest_on_instalments(shop):
    shop.regular_gst()
    fan, wire = shop.item("Fan", 590000, 1800), shop.item("Wire", 210000, 500)
    meena = shop.party("customer", "Meena", opening=5000)
    bill = shop.sell((fan, 1000), (wire, 1000), party=meena, paid=[])
    assert [(b["id"], b["total"]) for b in shop.ok("GET", f"/api/instalments/bills/{meena}")] == [(bill["id"], 800000)]
    plan = {"id": str(uuid4()), "party_id": meena, "total": 800000, "count": 6, "first_due": str(months_after(today(), 1)),
            "rate_bp": 1200}
    assert shop.owner.post("/api/instalments", json=plan).status_code == 422  # Which bill?
    plan["bill_id"] = bill["id"]
    assert shop.owner.post("/api/instalments", json=plan | {"total": 800100}).status_code == 422
    for _ in range(2):
        shop.ok("POST", "/api/instalments", json=plan)
    row, = shop.ok("GET", "/api/instalments")
    assert (row["total"], row["interest"], row["not_begun"], shop.balance("customer", meena)) == (848000, 48000, 40000, 853000)
    assert sum(one["amount"] for one in row["instalments"]) == 848000
    note = shop.ok("GET", f"/api/bills/{bill['id']}")["changes"][0]
    assert (note["kind"], note["total"]) == ("sale_debit", 48000)
    lines = shop.ok("GET", f"/api/returns/{note['id']}")["lines"]
    assert [(one["gst_bp"], one["total"]) for one in lines] == [(1800, 35400), (500, 12600)]
    shop.ok("POST", f"/api/instalments/{plan['id']}/payments", json={"id": str(uuid4()), "method": "upi", "amount": 100000})
    shop.ok("POST", f"/api/instalments/{plan['id']}/end")  # Only the first month has begun.
    assert shop.balance("customer", meena) == 853000 - 100000 - 40000
    assert shop.owner.post(f"/api/instalments/{plan['id']}/end").status_code == 404
    assert sum(one["balance"] for one in shop.ok("GET", "/api/accounts")["accounts"]) == 0


def test_a_paid_plan_keeps_its_interest(shop):
    meena = shop.party("customer", "Meena")
    bill = shop.sell((shop.item("Fan", 100000), 1000), party=meena, paid=[])
    plan = {"id": str(uuid4()), "party_id": meena, "total": 100000, "count": 2, "first_due": str(today()),
            "rate_bp": 1200, "bill_id": bill["id"]}
    shop.ok("POST", "/api/instalments", json=plan)
    shop.ok("POST", f"/api/instalments/{plan['id']}/payments", json={"id": str(uuid4()), "method": "upi", "amount": 102000})
    assert shop.owner.post(f"/api/instalments/{plan['id']}/end").status_code == 404
    assert shop.balance("customer", meena) == 0
