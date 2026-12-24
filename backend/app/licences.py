"""Licences that end soon: the shop's own, and those of the people it trades medicines with."""

from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter

from app.core import Caller, needs, today

router = APIRouter()

SOON = 60  # days


def licences(caller: Caller) -> list[dict]:
    """The shop's own licences, and those of its buyers and suppliers, that end soon or ended."""
    rows = caller.db.execute(
        "SELECT 'store' AS of, s.id, s.name, x.what, x.until FROM stores s CROSS JOIN LATERAL (VALUES "
        "  ('Drug licence', s.drug_licence_until), ('FSSAI licence', s.fssai_until)) x(what, until) "
        "WHERE x.until <= %(day)s UNION ALL "
        "SELECT p.kind, p.id, p.name, 'Drug licence', p.licence_until FROM parties p "
        "WHERE p.active AND p.licence_until <= %(day)s ORDER BY 5", {"day": today() + timedelta(days=SOON)},
    ).fetchall()
    return [row for row in rows if row["of"] == "store" or caller.can(f"{row['of']}s.list.view")]


@router.get("/api/licences")
def ending(caller: Annotated[Caller, needs("stores.list.view")]):
    return licences(caller)
