"""Records of personal data breaches, for the shops and for the service's own panel.

Section 8(6) of the Digital Personal Data Protection Act and rule 7 ask to tell the Data
Protection Board and each affected person without delay, and to give the Board a full report
within 72 hours of finding out. The screens write both texts from what is entered here.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import AwareDatetime, BaseModel, StringConstraints

from app.core import Caller, needs
from app.fields import Name, Note

router = APIRouter()

See = Annotated[Caller, needs("privacy.breaches.view")]
Edit = Annotated[Caller, needs("privacy.breaches.edit")]
Long = Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)]

ALL = (
    "SELECT b.*, b.source_id IS NOT NULL AS from_service, b.found_at + interval '72 hours' AS report_by "
    "FROM breaches b "
)


class Breach(BaseModel):
    title: Name
    found_at: AwareDatetime
    happened: Long = ""
    what: Long = ""
    extent: Long = ""
    consequences: Long = ""
    measures: Long = ""
    advice: Long = ""
    cause: Long = ""
    remedy: Long = ""
    board_told_at: AwareDatetime | None = None
    board_report_at: AwareDatetime | None = None
    people_told_at: AwareDatetime | None = None
    people_told_how: Note = ""
    closed_at: AwareDatetime | None = None


def add(db, business_id: UUID | None, body: Breach) -> dict:
    values = body.model_dump() | {"business_id": business_id}
    return db.execute(
        f"INSERT INTO breaches ({', '.join(values)}) VALUES ({', '.join(['%s'] * len(values))}) RETURNING id",
        list(values.values()),
    ).fetchone()


def save(db, breach_id: UUID, body: Breach) -> None:
    if body.closed_at and not (body.board_report_at and body.people_told_at):
        raise HTTPException(422, "First enter when the Board got the full report and when the people were told")
    values = body.model_dump()
    done = db.execute(
        f"UPDATE breaches SET {', '.join(f'{name} = %s' for name in values)} WHERE id = %s",
        (*values.values(), breach_id))
    if not done.rowcount:
        raise HTTPException(404, "Not found")


@router.get("/api/breaches")
def breaches(caller: See):
    return caller.db.execute(f"{ALL} ORDER BY b.closed_at IS NOT NULL, b.found_at DESC").fetchall()


@router.post("/api/breaches", status_code=201)
def add_breach(body: Breach, caller: Edit):
    return add(caller.db, caller.business_id, body)


@router.put("/api/breaches/{breach_id}", status_code=204)
def edit_breach(breach_id: UUID, body: Breach, caller: Edit):
    save(caller.db, breach_id, body)
