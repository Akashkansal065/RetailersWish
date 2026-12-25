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
        "WHERE p.active AND p.licence_until <= %(day)s UNION ALL "
        "SELECT 'employee', e.id, e.name, t.name, t.until FROM staff_things t JOIN employees e ON e.id = t.employee_id "
        "WHERE t.kind = 'paper' AND t.until <= %(day)s AND (e.left_on IS NULL OR e.left_on >= current_date) UNION ALL "
        "SELECT 'equipment', a.id, a.name, x.what, x.until FROM assets a CROSS JOIN LATERAL (VALUES "
        "  ('Service', a.service_on), ('Warranty', a.warranty_until), ('Insurance', a.insured_until)) x(what, until) "
        "WHERE NOT a.removed AND a.ended IS NULL AND x.until <= %(day)s "
        # An old warranty is no longer news.
        "  AND (x.what <> 'Warranty' OR x.until >= current_date) ORDER BY 5", {"day": today() + timedelta(days=SOON)},
    ).fetchall()
    see = {"store": "stores.list.view", "customer": "customers.list.view", "supplier": "suppliers.list.view",
           "employee": "staff.employees.view", "equipment": "money.accounts.view"}
    return [row for row in rows if caller.can(see[row["of"]])]


@router.get("/api/licences")
def ending(caller: Annotated[Caller, needs("stores.list.view")]):
    return licences(caller)
