"""A bill that the customer opens on a phone. The address is the only key, and it works for a year."""

import secrets
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from psycopg import Connection
from pydantic import Field

from app.core import Caller, needs
from app.db import transaction

router = APIRouter()


def token_for(db: Connection, business: UUID, document: UUID) -> str:
    db.execute(
        "INSERT INTO bill_links (document_id, business_id, token) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
        (document, business, secrets.token_urlsafe(18)))
    return db.execute("SELECT token FROM bill_links WHERE document_id = %s", (document,)).fetchone()["token"]


@router.post("/api/bills/{bill_id}/link")
def make_link(bill_id: UUID, caller: Annotated[Caller, needs("billing.counter.edit", "billing.bills.view")]):
    if not caller.db.execute(
        "SELECT 1 FROM documents WHERE id = %s AND kind = 'sale' AND (%s OR user_id = %s)",
        (bill_id, caller.can("billing.bills.view"), caller.user_id),
    ).fetchone():
        raise HTTPException(404, "Not found")
    return {"token": token_for(caller.db, caller.business_id, bill_id)}


@router.get("/api/bill-link/{token}")
def show(token: Annotated[str, Field(max_length=60)], request: Request):
    """What is printed on the bill, without the customer's phone, address or doctor."""
    with transaction(request.app.state.pool) as db:
        found = db.execute("SELECT * FROM find_bill_link(%s)", (token,)).fetchone()
        if not found:
            raise HTTPException(404, "This link does not work any more. Please ask the shop.")
        db.execute("SELECT set_config('app.business_id', %s, true)", (str(found["business_id"]),))
        bill = db.execute(
            "SELECT d.kind, d.number, d.at, d.party_name, d.party_gstin, d.place, d.gst_scheme, d.round_off, d.total, "
            "  '' AS note, d.due, d.advance, u.name AS made_by, s.drug_licence, s.pharmacist, s.fssai, s.name AS store, coalesce(s.gstin, b.gstin) AS own_gstin, "
            "  s.address AS store_address, NULL AS original_number FROM documents d JOIN users u ON u.id = d.user_id "
            "JOIN stores s ON s.id = d.store_id JOIN businesses b ON b.id = d.business_id WHERE d.id = %s", (found["document_id"],)).fetchone()
        bill["lines"] = db.execute(
            "SELECT line, item_id, name, hsn, unit, gst_bp, qty, free, price, discount, taxable, cgst, sgst, igst, total, "
            "  0 AS returned FROM document_lines WHERE document_id = %s ORDER BY line", (found["document_id"],)).fetchall()
        bill["payments"] = db.execute(
            "SELECT method, abs(amount) AS amount FROM money_entries WHERE document_id = %(id)s UNION ALL "
            "SELECT 'credit', abs(amount) FROM voucher_entries WHERE document_id = %(id)s UNION ALL "
            "SELECT 'points', amount FROM point_entries WHERE document_id = %(id)s AND kind = 'used'",
            {"id": found["document_id"]}).fetchall()
        bill["codes"] = db.execute(
            "SELECT * FROM (SELECT DISTINCT ON (kind) kind, number, ack, day, qr FROM document_codes "
            "  WHERE document_id = %s ORDER BY kind, seq DESC) c WHERE number <> ''", (found["document_id"],)).fetchall()
        shop = db.execute(
            "SELECT code, name, gst_scheme, gstin, state_code, phone, bill_footer, upi_id, medical, distributor, "
            "  (privacy_name || privacy_phone || privacy_email) <> '' AS privacy FROM businesses").fetchone()
    shop["gstin"] = bill.pop("own_gstin")
    return {"bill": bill, "shop": shop}
