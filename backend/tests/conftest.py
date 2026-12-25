"""Tests run on a real, temporary PostgreSQL database.

TEST_ADMIN_URL must be a role that may create databases and roles.
"""

import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo

from app import security
from app.admin import create_business
from app.core import financial_year
from app.taxes import round_off, times

SERVER = os.environ.get("TEST_ADMIN_URL", "postgresql:///postgres")
APP_HOST = os.environ.get("TEST_APP_HOST", "127.0.0.1")
BACKEND = Path(__file__).parent.parent
PASSWORD = "correct horse"
# Real password hashes are slow on purpose. Tests make thousands of them.
security._hasher = PasswordHasher(time_cost=1, memory_cost=64, parallelism=1)

# Whatever the tests did to the books, the sums kept for finished months have to be the real ones.
SUMS_THAT_ARE_WRONG = """
WITH kept AS (SELECT m.business_id, m.month, x.key AS account, x.value::bigint AS amount
              FROM account_months m CROSS JOIN jsonb_each_text(m.amounts) x WHERE x.value <> '0'),
real AS (SELECT business_id, month, account, sum(amount)::bigint AS amount FROM (
    SELECT p.business_id, p.account, p.amount, CASE WHEN date_trunc('month', p.at AT TIME ZONE 'Asia/Kolkata')
        < date_trunc('month', b.created_at AT TIME ZONE 'Asia/Kolkata') THEN date '1900-01-01'
        ELSE date_trunc('month', p.at AT TIME ZONE 'Asia/Kolkata')::date END AS month
    FROM postings p JOIN businesses b ON b.id = p.business_id
    WHERE NOT (p.source = 'opening' AND p.ref IN (SELECT id FROM stock_moves WHERE kind = 'opening'))) x
    WHERE (business_id, month) IN (SELECT business_id, month FROM account_months)
    GROUP BY 1, 2, 3 HAVING sum(amount) <> 0)
(SELECT * FROM kept EXCEPT SELECT * FROM real) UNION ALL (SELECT * FROM real EXCEPT SELECT * FROM kept)
"""


@pytest.fixture(scope="session", autouse=True)
def database():
    name = f"rw_test_{uuid4().hex[:12]}"
    with psycopg.connect(SERVER, autocommit=True) as server:
        server.execute(f"CREATE DATABASE {name}")
        server.execute(f"ALTER DATABASE {name} SET synchronous_commit = off")
        parts = psycopg.conninfo.conninfo_to_dict(SERVER) | {"dbname": name}
        host = parts.get("host", "")
        login = f"{parts.get('user', '')}:{parts.get('password', '')}@" if "user" in parts else ""
        port = f":{parts['port']}" if "port" in parts else ""
        os.environ["ADMIN_DATABASE_URL"] = f"postgresql://{login}{host}{port}/{name}"
        # Roles belong to the whole server, so parallel test runs take turns to add ours.
        server.execute("SELECT pg_advisory_lock(20261224)")
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True
        )
        server.execute("SELECT pg_advisory_unlock(20261224)")
        server.execute(f"CREATE ROLE {name} LOGIN PASSWORD 'test' IN ROLE retailerswish_app")
        os.environ["DATABASE_URL"] = make_conninfo(
            SERVER, host=APP_HOST, user=name, password="test", dbname=name
        )
        server.execute(f"CREATE ROLE {name}_panel LOGIN PASSWORD 'test' IN ROLE retailerswish_panel")
        os.environ["PANEL_DATABASE_URL"] = make_conninfo(
            SERVER, host=APP_HOST, user=f"{name}_panel", password="test", dbname=name
        )
        os.environ["SECRETS_KEY"] = "11" * 32
        os.environ["INSECURE_COOKIES"] = "1"
        yield
        with psycopg.connect(os.environ["ADMIN_DATABASE_URL"]) as db:
            wrong = db.execute(SUMS_THAT_ARE_WRONG).fetchall()
        server.execute(f"DROP DATABASE {name} WITH (FORCE)")
        server.execute(f"DROP ROLE {name}")
        server.execute(f"DROP ROLE {name}_panel")
        assert not wrong, "account_months differs from postings"


@pytest.fixture
def admin():
    with psycopg.connect(os.environ["ADMIN_DATABASE_URL"], autocommit=True) as db:
        yield db


def run_admin(*args, password=PASSWORD):
    return subprocess.run(
        [sys.executable, "-m", "app.admin", *args],
        cwd=BACKEND, input=password + "\n", text=True, capture_output=True, check=False,
    )


@pytest.fixture
def server():
    from app.main import app

    with TestClient(app) as client:
        yield client.app


class Shop:
    """A new business with one owner. sign_in() gives a separate browser."""

    def __init__(self, app):
        self.app = app
        self.code = f"shop-{uuid4().hex[:10]}"
        with psycopg.connect(os.environ["ADMIN_DATABASE_URL"]) as db:
            create_business(db, self.code, "Test Shop", "Anita", "anita", PASSWORD)
        self.owner = self.sign_in("anita")

    def try_sign_in(self, username, password=PASSWORD):
        browser = TestClient(self.app)
        body = {"shop_code": self.code, "username": username, "password": password}
        return browser, browser.post("/api/login", json=body)

    def sign_in(self, username, password=PASSWORD):
        browser, reply = self.try_sign_in(username, password)
        assert reply.status_code == 204, reply.text
        return browser

    def role(self, name):
        return next(r["id"] for r in self.owner.get("/api/roles").json() if r["name"] == name)

    def new_role(self, name, *permissions):
        reply = self.owner.post("/api/roles", json={"name": name, "permissions": permissions})
        assert reply.status_code == 201, reply.text
        return reply.json()["id"]

    def add(self, username, role="Cashier"):
        reply = self.owner.post("/api/users", json={
            "username": username, "name": username.title(), "role_id": self.role(role),
            "password": PASSWORD,
        })
        assert reply.status_code == 201, reply.text
        return reply.json()["id"]

    def ok(self, method, path, who=None, **more):
        reply = (who or self.owner).request(method, path, **more)
        assert reply.is_success, f"{method} {path}: {reply.status_code} {reply.text}"
        return reply.json() if reply.content else None

    # ---- Trading helpers. Money is in paise and quantities in thousandths. ----

    def regular_gst(self, gstin="27ABCDE1234F1Z5"):
        self.ok("PATCH", "/api/business", json={"gst_scheme": "regular", "gstin": gstin})

    def item(self, name, price=10000, gst=0, **more):
        body = {"id": str(uuid4()), "name": name, "price": price, "gst_bp": gst, **more}
        self.ok("POST", "/api/items", json=body)
        return body

    def party(self, kind, name, **more):
        party_id = str(uuid4())
        if kind == "supplier":  # Without one there is no GST to claim.
            more.setdefault("gstin", "27AAAPL1234C1ZV")
        self.ok("POST", f"/api/{kind}s", json={"id": party_id, "name": name, **more})
        return party_id

    def balance(self, kind, party_id):
        return self.ok("GET", f"/api/{kind}s/{party_id}")["balance"]

    def stock(self):
        return {row["name"]: row["stock"] for row in self.ok("GET", "/api/stock")}

    def bill(self, *lines, paid=None, who=None, at=None, party=None, **more):
        """Make a bill as the counter's device does. A line is (item, qty) or
        (item, qty, discount). paid is a list of (method, amount), by default all cash."""
        who = who or self.owner
        if not hasattr(self, "counter"):
            self.counter = self.ok(
                "POST", "/api/counters", who, json={"name": "Front", "device_id": str(uuid4())}
            )["code"]
            self.seq = 0
        self.seq += 1
        at = at or datetime.now(UTC)
        business = self.ok("GET", "/api/business")
        regular = business["gst_scheme"] == "regular"
        rows, net = [], 0
        for item, qty, *discount in lines:
            row = {
                "item_id": item["id"], "name": item["name"], "hsn": item.get("hsn", ""),
                "unit": "PCS", "gst_bp": item["gst_bp"] if regular else 0, "qty": qty,
                "price": item["price"], "discount": discount[0] if discount else 0,
            }
            rows.append(row)
            net += times(row["price"], qty) - row["discount"]
        total = net + round_off(net)
        paid = [("cash", total)] if paid is None else paid
        return {
            "id": str(uuid4()), "counter": self.counter, "seq": self.seq,
            "number": f"{self.counter}/{financial_year(at)}/{self.seq:06d}",
            "at": at.isoformat(), "user_id": self.ok("GET", "/api/me", who)["id"],
            "party_id": party, "gst_scheme": business["gst_scheme"],
            "place": business["state_code"], "lines": rows, "round_off": round_off(net),
            "total": total, "payments": [{"method": m, "amount": a} for m, a in paid if a], **more,
        }

    def send(self, *bills, who=None):
        replies = self.ok("POST", "/api/bills", who, json=list(bills))
        return [reply.get("reason") or reply["status"] for reply in replies]

    def sell(self, *lines, **more):
        bill = self.bill(*lines, **more)
        assert self.send(bill, who=more.get("who")) == ["saved"]
        return bill


@pytest.fixture
def shop(server):
    return Shop(server)


@pytest.fixture
def other_shop(server):
    return Shop(server)


@pytest.fixture
def panel_server():
    from app.panel.main import app

    with TestClient(app) as client:
        yield client.app


class Panel:
    """The service's own panel, with one owner. sign_in() gives a separate browser."""

    def __init__(self, app):
        self.app = app
        self.username = f"owner-{uuid4().hex[:10]}"
        done = run_admin("panel-owner", "--username", self.username, "--name", "Mayank")
        assert done.returncode == 0, done.stderr
        self.owner = self.sign_in(self.username)

    def try_sign_in(self, username, password=PASSWORD, code=""):
        browser = TestClient(self.app)
        return browser, browser.post(
            "/api/login", json={"username": username, "password": password, "code": code})

    def sign_in(self, username, password=PASSWORD, code=""):
        browser, reply = self.try_sign_in(username, password, code)
        assert reply.status_code == 204, reply.text
        return browser

    def member(self, *permissions):
        """A person on the team whose role has exactly these permissions."""
        name = f"m-{uuid4().hex[:10]}"
        role = self.ok("POST", "/api/roles", json={"name": name, "permissions": permissions})["id"]
        self.ok("POST", "/api/people", json={
            "username": name, "name": name, "role_id": role, "password": PASSWORD})
        return self.sign_in(name)

    def ok(self, method, path, who=None, **more):
        reply = (who or self.owner).request(method, path, **more)
        assert reply.status_code < 300, reply.text
        return reply.json() if reply.content else None


@pytest.fixture
def panel(panel_server):
    return Panel(panel_server)
