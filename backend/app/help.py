"""Questions from a shop to the people who run the service, and problems on its screens."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, StringConstraints

from app import faults
from app.core import Caller, SignedIn, lock
from app.fields import Name

router = APIRouter()

Message = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
PER_DAY = 20


def sees_all(caller: Caller) -> bool:
    return caller.can("help.requests.view")


@router.get("/api/help")
def questions(caller: SignedIn):
    """People see their own questions. "Everyone's questions to support" shows the others' too."""
    return caller.db.execute(
        "SELECT t.id, t.number, t.subject, t.state, t.created_at, t.changed_at, u.name AS by "
        "FROM tickets t JOIN users u ON u.id = t.user_id WHERE %s OR t.user_id = %s "
        "ORDER BY t.changed_at DESC LIMIT 200", (sees_all(caller), caller.user_id),
    ).fetchall()


class Question(BaseModel):
    id: UUID
    subject: Name
    text: Message
    privacy: bool = False  # about the person's own data, which has to be answered within 90 days


@router.post("/api/help", status_code=204)
def ask(body: Question, caller: SignedIn):
    lock(caller, "help")
    if caller.db.execute("SELECT 1 FROM tickets WHERE id = %s", (body.id,)).fetchone():
        return
    today = caller.db.execute(
        "SELECT count(*) AS n FROM tickets WHERE created_at > now() - interval '1 day'").fetchone()["n"]
    if today >= PER_DAY:
        raise HTTPException(429, "Your shop asked many questions today. Please add to one of them.")
    caller.db.execute(
        "INSERT INTO tickets (id, business_id, user_id, subject, privacy) VALUES (%s, %s, %s, %s, %s)",
        (body.id, caller.business_id, caller.user_id, body.subject, body.privacy),
    )
    write(caller, body.id, body.text)


def write(caller: Caller, ticket: UUID, text: str) -> None:
    caller.db.execute(
        "INSERT INTO ticket_messages (business_id, ticket_id, user_id, text) VALUES (%s, %s, %s, %s)",
        (caller.business_id, ticket, caller.user_id, text),
    )


def find(caller: Caller, ticket: UUID) -> dict:
    found = caller.db.execute(
        "SELECT id, number, subject, state, user_id FROM tickets WHERE id = %s", (ticket,)).fetchone()
    if not found or not (sees_all(caller) or found["user_id"] == caller.user_id):
        raise HTTPException(404, "Not found")
    return found


@router.get("/api/help/{ticket}")
def question(ticket: UUID, caller: SignedIn):
    found = find(caller, ticket)
    # The shop hears from "RetailersWish support", not from a named person.
    found["messages"] = caller.db.execute(
        "SELECT m.id, m.at, m.text, u.name AS by FROM ticket_messages m "
        "LEFT JOIN users u ON u.id = m.user_id WHERE m.ticket_id = %s ORDER BY m.id", (ticket,),
    ).fetchall()
    return found


class Reply(BaseModel):
    text: Message


@router.post("/api/help/{ticket}", status_code=204)
def reply(ticket: UUID, body: Reply, caller: SignedIn):
    find(caller, ticket)
    write(caller, ticket, body.text)
    caller.db.execute("UPDATE tickets SET state = 'open', changed_at = now() WHERE id = %s", (ticket,))


@router.post("/api/help/{ticket}/close", status_code=204)
def close(ticket: UUID, caller: SignedIn):
    find(caller, ticket)
    caller.db.execute("UPDATE tickets SET state = 'closed', changed_at = now() WHERE id = %s", (ticket,))


class ScreenProblem(BaseModel):
    place: Annotated[str, Field(max_length=300)]
    message: Annotated[str, Field(max_length=1000)]
    details: Annotated[str, Field(max_length=8000)] = ""


@router.post("/api/screen-problem")
def screen_problem(body: ScreenProblem, caller: SignedIn, request: Request):
    """Sent by the screens themselves when one of them breaks."""
    _, device = faults.visitor(request)
    return {"reference": faults.report(
        request.app.state.pool, "screen", f"screen {body.message}", body.place, body.message,
        f"{body.details}\n\n{device}", (caller.business_id, caller.user_id),
    )}
