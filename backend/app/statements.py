"""A customer's account that opens on a phone. The address is the only key. It always shows the
current account, and stops when the customer is erased or after a year."""

import secrets
from datetime import timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from psycopg import Connection
from pydantic import Field

from app.core import Caller, day_start, needs, today
from app.db import transaction
from app.dues import open_bills
from app.parties import find_party

router = APIRouter()
DAYS = 92


def token_for(db: Connection, business: UUID, party: UUID) -> str:
    db.execute(
        "INSERT INTO statement_links (party_id, business_id, token) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
        (party, business, secrets.token_urlsafe(18)))
    return db.execute("SELECT token FROM statement_links WHERE party_id = %s", (party,)).fetchone()["token"]


@router.post("/api/customers/{party_id}/statement-link")
def make_link(party_id: UUID, caller: Annotated[Caller, needs("customers.list.view")]):
    find_party(caller, party_id, "customer")
    return {"token": token_for(caller.db, caller.business_id, party_id)}


@router.get("/api/statement-link/{token}")
def show(token: Annotated[str, Field(max_length=60)], request: Request):
    since = day_start(today() - timedelta(days=DAYS))
    with transaction(request.app.state.pool) as db:
        found = db.execute("SELECT * FROM find_statement_link(%s)", (token,)).fetchone()
        if not found:
            raise HTTPException(404, "This link does not work any more. Please ask the shop.")
        db.execute("SELECT set_config('app.business_id', %s, true)", (str(found["business_id"]),))
        party = found["party_id"]
        return {
            "shop": db.execute("SELECT name, phone, upi_id, link_orders FROM businesses").fetchone(),
            "name": db.execute("SELECT name FROM parties WHERE id = %s", (party,)).fetchone()["name"],
            "since": since,
            "open": [{key: one[key] for key in ("at", "number", "due", "left")} for one in open_bills(db, party)],
            "opening": db.execute(
                "SELECT coalesce(sum(amount), 0)::bigint AS n FROM party_entries WHERE party_id = %s AND at < %s",
                (party, since)).fetchone()["n"],
            "entries": db.execute(
                "SELECT e.at, e.kind, e.amount, coalesce(d.number, '') AS number, d.kind AS document_kind "
                "FROM party_entries e LEFT JOIN documents d ON d.id = e.document_id "
                "WHERE e.party_id = %s AND e.at >= %s ORDER BY e.at", (party, since)).fetchall(),
        }
