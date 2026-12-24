"""Tests run on a real, temporary PostgreSQL database.

TEST_ADMIN_URL must be a role that may create databases and roles.
"""

import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo

SERVER = os.environ.get("TEST_ADMIN_URL", "postgresql:///postgres")
APP_HOST = os.environ.get("TEST_APP_HOST", "127.0.0.1")
BACKEND = Path(__file__).parent.parent
PASSWORD = "correct horse"


@pytest.fixture(scope="session", autouse=True)
def database():
    name = f"rw_test_{uuid4().hex[:12]}"
    with psycopg.connect(SERVER, autocommit=True) as server:
        server.execute(f"CREATE DATABASE {name}")
        parts = psycopg.conninfo.conninfo_to_dict(SERVER) | {"dbname": name}
        host = parts.get("host", "")
        login = f"{parts.get('user', '')}:{parts.get('password', '')}@" if "user" in parts else ""
        port = f":{parts['port']}" if "port" in parts else ""
        os.environ["ADMIN_DATABASE_URL"] = f"postgresql://{login}{host}{port}/{name}"
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, check=True
        )
        server.execute(f"CREATE ROLE {name} LOGIN PASSWORD 'test' IN ROLE retailerswish_app")
        os.environ["DATABASE_URL"] = make_conninfo(
            SERVER, host=APP_HOST, user=name, password="test", dbname=name
        )
        os.environ["INSECURE_COOKIES"] = "1"
        yield
        server.execute(f"DROP DATABASE {name} WITH (FORCE)")
        server.execute(f"DROP ROLE {name}")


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
        done = run_admin(
            "create-business", "--code", self.code, "--name", "Test Shop",
            "--owner", "Anita", "--username", "anita",
        )
        assert done.returncode == 0, done.stderr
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


@pytest.fixture
def shop(server):
    return Shop(server)


@pytest.fixture
def other_shop(server):
    return Shop(server)
