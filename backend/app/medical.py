"""What a medical store needs: who prescribed a medicine and for whom, the registers that
the Drugs Rules ask for, and reminders when a patient's medicine runs out.

Rule 65 asks for the prescriber and the patient on every sale of a Schedule H, H1 or X
medicine, and for a separate register of Schedule H1.
"""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, StringConstraints

from app.core import Caller, between, needs, today
from app.fields import Address, Phone

router = APIRouter()

Person = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class Prescription(BaseModel):
    patient: Person
    patient_address: Address = ""
    phone: Phone = ""
    doctor: Person
    doctor_reg: Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)] = ""
    doctor_address: Address = ""
    day: date | None = None  # on the prescription
    refill_on: date | None = None
    refill_ok: bool = False  # Without the patient's word nobody reminds them.
    # Section 9 asks for a parent's consent before a child's data is used.
    guardian: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""
    guardian_proof: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""


def save(caller: Caller, document_id: UUID, rx: Prescription) -> None:
    values = rx.model_dump() | {"document_id": document_id, "business_id": caller.business_id}
    caller.db.execute(
        f"INSERT INTO prescriptions ({', '.join(values)}) "
        f"VALUES ({', '.join(['%s'] * len(values))})", list(values.values()),
    )


def problems(caller: Caller, bill, items: dict[UUID, dict], customer: dict | None) -> list[str]:
    """What the owner should look at on a bill with medicines."""
    business = caller.db.execute("SELECT medical, rx_ask FROM businesses").fetchone()
    schedules = {items[line.item_id]["schedule"] for line in bill.lines} - {""}
    if not business["medical"] or not schedules:
        return []
    if customer and customer["wholesale"]:  # Another chemist buys on a licence, not a prescription.
        return [] if customer["drug_licence"] else ["The buyer's drug licence is not entered"]
    if bill.rx or (business["rx_ask"] == "H1" and schedules == {"H"}):
        return []
    return ["The doctor and patient are missing"]


def doctors(caller: Caller) -> list[dict]:
    """Doctors of the last year, so that the counter fills in their details."""
    return caller.db.execute(
        "SELECT DISTINCT ON (lower(r.doctor)) r.doctor, r.doctor_reg, r.doctor_address "
        "FROM prescriptions r JOIN documents d ON d.id = r.document_id "
        "WHERE d.at > now() - interval '1 year' ORDER BY lower(r.doctor), d.at DESC LIMIT 1000"
    ).fetchall()


@router.get("/api/medical/register")
def register(
    start: date, end: date, caller: Annotated[Caller, needs("medical.register.view")],
    schedule: Literal["all", "H", "H1", "X"] = "H1",
):
    """Every sale of these medicines, in the order they were made. Quantities are what the
    patient kept."""
    return caller.db.execute(
        "SELECT d.id, d.number, d.at, d.party_name, coalesce(r.patient, '') AS patient, "
        "  coalesce(r.patient_address, '') AS patient_address, coalesce(r.phone, '') AS phone, "
        "  coalesce(r.doctor, '') AS doctor, coalesce(r.doctor_reg, '') AS doctor_reg, "
        "  coalesce(r.doctor_address, '') AS doctor_address, r.day, l.line, l.name, l.schedule, "
        "  i.brand, i.pack, l.unit, CASE WHEN p.wholesale THEN p.drug_licence ELSE '' END AS licence, "
        "  b.batches, b.expires, l.qty + l.free AS qty, coalesce((SELECT sum(x.qty + x.free) "
        "    FROM document_lines x JOIN documents c ON c.id = x.document_id "
        "    WHERE c.original_id = d.id AND x.line = l.line), 0)::bigint AS returned, "
        "  u.name AS made_by, s.name AS store "
        "FROM document_lines l JOIN documents d ON d.id = l.document_id "
        "JOIN items i ON i.id = l.item_id JOIN users u ON u.id = d.user_id "
        "JOIN stores s ON s.id = d.store_id LEFT JOIN parties p ON p.id = d.party_id "
        "LEFT JOIN prescriptions r ON r.document_id = d.id "
        "LEFT JOIN LATERAL (SELECT string_agg(DISTINCT b.number, ', ') AS batches, "
        "    min(b.expires) AS expires FROM stock_moves m JOIN batches b ON b.id = m.batch_id "
        "    WHERE m.document_id = d.id AND m.item_id = l.item_id AND m.line = l.line) b ON true "
        "WHERE d.kind = 'sale' AND d.at >= %(start)s AND d.at < %(end)s AND l.schedule <> '' "
        "  AND (%(schedule)s = 'all' OR l.schedule = %(schedule)s) ORDER BY d.at, d.number, l.line",
        dict(zip(("start", "end"), between(start, end), strict=True)) | {"schedule": schedule},
    ).fetchall()


@router.get("/api/medical/doctors")
def by_doctor(start: date, end: date, caller: Annotated[Caller, needs("medical.register.view")]):
    return caller.db.execute(
        "SELECT max(r.doctor) AS doctor, max(r.doctor_reg) AS doctor_reg, count(*) AS bills, "
        "  count(DISTINCT lower(r.patient)) AS patients, sum(d.total)::bigint AS total "
        "FROM prescriptions r JOIN documents d ON d.id = r.document_id "
        "WHERE d.at >= %s AND d.at < %s GROUP BY lower(r.doctor) ORDER BY total DESC",
        between(start, end),
    ).fetchall()


@router.get("/api/medical/refills")
def refills(caller: Annotated[Caller, needs("medical.refills.view")]):
    """Patients whose medicine runs out within a week, or ran out in the last month."""
    return caller.db.execute(
        "SELECT r.document_id AS id, r.patient, coalesce(nullif(r.phone, ''), p.phone, '') AS phone, "
        "  r.doctor, r.refill_on, d.number, d.at, "
        "  (SELECT string_agg(l.name, ', ' ORDER BY l.line) FROM document_lines l "
        "   WHERE l.document_id = d.id) AS medicines "
        "FROM prescriptions r JOIN documents d ON d.id = r.document_id "
        "LEFT JOIN parties p ON p.id = d.party_id "
        "WHERE r.refill_ok AND r.refill_on BETWEEN %(day)s - 30 AND %(day)s + 7 "
        "  AND NOT EXISTS (SELECT FROM refill_calls c WHERE c.document_id = r.document_id) "
        "  AND NOT EXISTS (SELECT FROM refill_stops t WHERE t.at > d.at AND t.phone IN "
        "    (phone_key(r.phone), phone_key(coalesce(p.phone, '')))) "
        "ORDER BY r.refill_on, r.patient", {"day": today()},
    ).fetchall()


@router.post("/api/medical/refills/{document_id}/done", status_code=204)
def refill_done(document_id: UUID, caller: Annotated[Caller, needs("medical.refills.edit")]):
    if not caller.db.execute(
        "SELECT 1 FROM prescriptions r JOIN documents d ON d.id = r.document_id "
        "WHERE r.document_id = %s", (document_id,),
    ).fetchone():
        raise HTTPException(404, "Not found")
    caller.db.execute(
        "INSERT INTO refill_calls (document_id, business_id, user_id) VALUES (%s, %s, %s) "
        "ON CONFLICT DO NOTHING", (document_id, caller.business_id, caller.user_id),
    )
