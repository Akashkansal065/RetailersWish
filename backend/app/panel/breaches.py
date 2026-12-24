"""Breaches of the service itself. RetailersWish handles the shops' data for them, so it has to
tell each affected shop, and the shop then tells its own customers and staff."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.breaches import ALL, Breach, add, save
from app.panel.core import Member, needs

router = APIRouter()

See = Annotated[Member, needs("privacy.breaches.view")]
Edit = Annotated[Member, needs("privacy.breaches.edit")]
# What only the service knows. How many of a shop's people are affected is for the shop.
SENT = ["title", "found_at", "happened", "what", "consequences", "measures", "advice", "cause", "remedy"]


@router.get("/api/breaches")
def breaches(member: See):
    return member.db.execute(
        f"SELECT x.*, coalesce((SELECT json_agg(json_build_object('id', s.id, 'name', s.name, "
        "    'done', c.closed_at IS NOT NULL) ORDER BY s.name) FROM breaches c JOIN businesses s ON s.id = c.business_id "
        "    WHERE c.source_id = x.id), '[]') AS shops "
        f"FROM ({ALL}) x WHERE x.business_id IS NULL ORDER BY x.closed_at IS NOT NULL, x.found_at DESC").fetchall()


@router.post("/api/breaches", status_code=201)
def add_breach(body: Breach, member: Edit):
    row = add(member.db, None, body)
    member.log("Wrote down a breach", title=body.title)
    return row


def find(member: Member, breach: UUID) -> dict:
    row = member.db.execute(
        "SELECT * FROM breaches WHERE id = %s AND business_id IS NULL", (breach,)).fetchone()
    if not row:
        raise HTTPException(404, "Not found")
    return row


@router.put("/api/breaches/{breach}", status_code=204)
def edit_breach(breach: UUID, body: Breach, member: Edit):
    old = find(member, breach)
    save(member.db, breach, body)
    member.log("Changed a breach", title=body.title, changed=[
        key for key, value in body.model_dump().items() if value != old[key]])


class Tell(BaseModel):
    shops: Annotated[list[UUID], Field(min_length=1, max_length=10_000)] | None  # None is every shop


@router.post("/api/breaches/{breach}/tell")
def tell(breach: UUID, body: Tell, member: Edit):
    """Each shop gets its own copy to complete, and sees it on every page until it is closed.
    Sending again brings an open copy up to date."""
    row = find(member, breach)
    told = member.db.execute(
        f"INSERT INTO breaches (business_id, source_id, {', '.join(SENT)}) "
        f"SELECT b.id, %(id)s, {', '.join(f'%({name})s' for name in SENT)} FROM businesses b "
        "JOIN subscriptions s ON s.business_id = b.id "
        "WHERE %(all)s AND s.state <> 'closed' OR b.id = ANY(%(shops)s) "
        "ON CONFLICT (source_id, business_id) DO UPDATE SET "
        f"  {', '.join(f'{name} = excluded.{name}' for name in SENT)} WHERE breaches.closed_at IS NULL",
        {**row, "all": body.shops is None, "shops": body.shops or []}).rowcount
    member.log("Told shops about a breach", title=row["title"], shops=told)
    return {"told": told}


@router.get("/api/privacy-contact")
def contact(member: See):
    """For the texts to the Board and to the people."""
    return member.db.execute(
        "SELECT seller_name AS name, privacy_name, coalesce(nullif(privacy_phone, ''), support_phone) AS privacy_phone, "
        "  coalesce(nullif(privacy_email, ''), support_email) AS privacy_email FROM service_settings").fetchone()
