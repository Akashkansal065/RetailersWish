"""Questions from shops, errors that happened by themselves, and announcements."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import AwareDatetime, BaseModel, StringConstraints

from app.panel.core import Member, needs

router = APIRouter()

SeeQuestions = Annotated[Member, needs("support.questions.view")]
EditQuestions = Annotated[Member, needs("support.questions.edit")]
SeeProblems = Annotated[Member, needs("support.problems.view")]


@router.get("/api/questions")
def questions(member: SeeQuestions, state: Literal["open", "all"] = "open", shop: UUID | None = None):
    return member.db.execute(
        "SELECT t.id, t.number, t.subject, t.state, t.privacy, t.created_at + interval '90 days' AS answer_by, t.created_at, t.changed_at, u.name AS by, b.name AS shop, "
        "  b.id AS shop_id FROM tickets t JOIN users u ON u.id = t.user_id JOIN businesses b ON b.id = t.business_id "
        "WHERE (%(state)s = 'all' OR t.state = 'open') AND (%(shop)s::uuid IS NULL OR b.id = %(shop)s) "
        "ORDER BY t.state = 'open' DESC, CASE WHEN t.state = 'open' THEN t.changed_at END, t.changed_at DESC LIMIT 300",
        {"state": state, "shop": shop}).fetchall()


def find(member: Member, ticket: UUID) -> dict:
    row = member.db.execute(
        "SELECT t.id, t.number, t.subject, t.state, t.privacy, t.created_at + interval '90 days' AS answer_by, t.business_id AS shop_id, b.name AS shop, u.name AS by, "
        "  s.contact_phone FROM tickets t JOIN businesses b ON b.id = t.business_id JOIN users u ON u.id = t.user_id "
        "JOIN subscriptions s ON s.business_id = b.id WHERE t.id = %s", (ticket,)).fetchone()
    if not row:
        raise HTTPException(404, "Not found")
    return row


@router.get("/api/questions/{ticket}")
def question(ticket: UUID, member: SeeQuestions):
    return {**find(member, ticket), "messages": member.db.execute(
        "SELECT m.id, m.at, m.text, coalesce(u.name, p.name) AS by, m.panel_user_id IS NOT NULL AS ours "
        "FROM ticket_messages m LEFT JOIN users u ON u.id = m.user_id LEFT JOIN panel_users p ON p.id = m.panel_user_id "
        "WHERE m.ticket_id = %s ORDER BY m.id", (ticket,)).fetchall()}


class Answer(BaseModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


@router.post("/api/questions/{ticket}", status_code=204)
def answer(ticket: UUID, body: Answer, member: EditQuestions):
    row = find(member, ticket)
    member.db.execute(
        "INSERT INTO ticket_messages (business_id, ticket_id, panel_user_id, text) VALUES (%s, %s, %s, %s)",
        (row["shop_id"], ticket, member.user_id, body.text))
    member.db.execute("UPDATE tickets SET state = 'answered', changed_at = now() WHERE id = %s", (ticket,))
    member.log("Answered a question", row["shop_id"], number=row["number"])


@router.post("/api/questions/{ticket}/close", status_code=204)
def close(ticket: UUID, member: EditQuestions):
    row = find(member, ticket)
    member.db.execute("UPDATE tickets SET state = 'closed', changed_at = now() WHERE id = %s", (ticket,))
    member.log("Closed a question", row["shop_id"], number=row["number"])


# ---- Errors ----


@router.get("/api/problems")
def problems(member: SeeProblems, solved: bool = False, reference: str = "", shop: UUID | None = None):
    """Repeats of one problem are one row. A solved one comes back when it happens again."""
    return member.db.execute(
        "SELECT * FROM (SELECT DISTINCT ON (e.kind) e.kind, e.source, e.place, e.message, e.at AS last, "
        "    count(*) OVER w AS times, min(e.at) OVER w AS first, bool_and(e.solved_at IS NOT NULL) OVER w AS solved, "
        "    (SELECT count(DISTINCT x.business_id) FROM error_log x WHERE x.kind = e.kind) AS shops "
        "  FROM error_log e WHERE (%(reference)s = '' OR e.reference = upper(%(reference)s)) "
        "    AND (%(shop)s::uuid IS NULL OR e.business_id = %(shop)s) "
        "  WINDOW w AS (PARTITION BY e.kind) ORDER BY e.kind, e.id DESC) x "
        "WHERE x.solved = %(solved)s OR %(reference)s <> '' ORDER BY x.last DESC LIMIT 300",
        {"solved": solved, "reference": reference.strip(), "shop": shop}).fetchall()


@router.get("/api/problems/{kind}")
def problem(kind: str, member: SeeProblems):
    return member.db.execute(
        "SELECT e.id, e.at, e.source, e.reference, e.place, e.message, e.details, e.solved_at, "
        "  b.name AS shop, u.name AS person FROM error_log e LEFT JOIN businesses b ON b.id = e.business_id "
        "LEFT JOIN users u ON u.id = e.user_id WHERE e.kind = %s ORDER BY e.id DESC LIMIT 50", (kind,)).fetchall()


@router.post("/api/problems/{kind}/solve", status_code=204)
def solve(kind: str, member: Annotated[Member, needs("support.problems.edit")]):
    done = member.db.execute(
        "UPDATE error_log SET solved_at = now() WHERE kind = %s AND solved_at IS NULL RETURNING message",
        (kind,)).fetchall()
    if not done:
        raise HTTPException(404, "Not found")
    member.log("Marked an error as solved", error=done[0]["message"][:200], times=len(done))


# ---- Announcements ----


class Announcement(BaseModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    starts_at: AwareDatetime
    ends_at: AwareDatetime


@router.get("/api/announcements")
def announcements(member: Annotated[Member, needs("support.announcements.view")]):
    return member.db.execute("SELECT * FROM announcements ORDER BY starts_at DESC LIMIT 100").fetchall()


@router.post("/api/announcements", status_code=201)
def announce(body: Announcement, member: Annotated[Member, needs("support.announcements.edit")]):
    if body.ends_at <= max(body.starts_at, datetime.now(body.ends_at.tzinfo)):
        raise HTTPException(422, "It has to end after it starts, and not in the past")
    added = member.db.execute(
        "INSERT INTO announcements (text, starts_at, ends_at) VALUES (%s, %s, %s) RETURNING id",
        (body.text, body.starts_at, body.ends_at)).fetchone()
    member.log("Added an announcement", text=body.text)
    return added


@router.delete("/api/announcements/{announcement}", status_code=204)
def take_down(announcement: UUID, member: Annotated[Member, needs("support.announcements.edit")]):
    gone = member.db.execute(
        "DELETE FROM announcements WHERE id = %s RETURNING text", (announcement,)).fetchone()
    if not gone:
        raise HTTPException(404, "Not found")
    member.log("Removed an announcement", text=gone["text"])
