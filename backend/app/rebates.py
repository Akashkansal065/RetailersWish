"""A discount for what a customer bought over some months. It lowers their dues and is an expense of the
shop. The GST of the bills stays as it is, so no credit note with tax is needed."""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, model_validator

from app.core import Caller, every_store, lock, needs, today
from app.fields import MAX_AMOUNT, Name
from app.parties import add_entry
from app.reports import SALES, SIGN, dates
from app.taxes import divide

router = APIRouter()

See = Annotated[Caller, needs("billing.offers.view")]
Edit = Annotated[Caller, needs("billing.offers.edit")]
Slab = tuple[Annotated[int, Field(gt=0, le=MAX_AMOUNT)], Annotated[int, Field(gt=0, le=10000)]]


class Rebate(BaseModel):
    id: UUID
    name: Name
    starts: date
    ends: date
    scope: Literal["category", "brand", "all"] = "all"
    scope_name: Annotated[str, Field(max_length=60)] = ""
    slabs: Annotated[list[Slab], Field(min_length=1, max_length=10)]

    @model_validator(mode="after")
    def fits(self):
        if not self.starts <= self.ends or (self.ends - self.starts).days > 400:
            raise ValueError("choose a period of up to 400 days, with the first day first")
        if self.scope != "all" and not self.scope_name.strip():
            raise ValueError(f"choose the {self.scope}")
        self.slabs = sorted(self.slabs)
        if len({amount for amount, _ in self.slabs}) < len(self.slabs):
            raise ValueError("two steps start at the same amount")
        return self


class Give(BaseModel):
    id: UUID
    party_id: UUID


@router.get("/api/rebates")
def rebates(caller: See):
    return caller.db.execute("SELECT * FROM rebates ORDER BY ends DESC, name").fetchall()


@router.post("/api/rebates", status_code=204)
def add_rebate(body: Rebate, caller: Edit):
    values = body.model_dump() | {"slabs": Jsonb(body.slabs), "business_id": caller.business_id}
    caller.db.execute(
        f"INSERT INTO rebates ({', '.join(values)}) VALUES ({', '.join(['%s'] * len(values))}) ON CONFLICT (id) DO NOTHING",
        list(values.values()))


@router.delete("/api/rebates/{rebate_id}", status_code=204)
def drop_rebate(rebate_id: UUID, caller: Edit):
    if caller.db.execute("SELECT 1 FROM rebates_given WHERE rebate_id = %s", (rebate_id,)).fetchone():
        raise HTTPException(409, "Some customers got this discount already")
    caller.db.execute("DELETE FROM rebates WHERE id = %s", (rebate_id,))


@router.get("/api/rebates/{rebate_id}")
def reached(rebate_id: UUID, caller: See, party_id: UUID | None = None):
    """What each customer bought before tax, less what came back, and the discount for all of it."""
    rebate = caller.db.execute("SELECT * FROM rebates WHERE id = %s", (rebate_id,)).fetchone()
    if not rebate:
        raise HTTPException(404, "Not found")
    column = {"category": "i.category", "brand": "i.brand"}.get(rebate["scope"])
    where = f"AND lower(trim({column})) = lower(trim(%(name)s))" if column else ""
    with every_store(caller):
        rows = caller.db.execute(
            f"SELECT p.id, p.name, sum({SIGN} * l.taxable)::bigint AS bought, "
            # A discount that was cancelled can be given again.
            "  (SELECT -e.amount FROM rebates_given g JOIN party_entries e ON e.id = g.entry_id WHERE g.rebate_id = %(rebate)s "
            "    AND g.party_id = p.id AND NOT EXISTS (SELECT FROM party_entries r WHERE r.reverses = e.id) LIMIT 1) AS given "
            "FROM documents d JOIN document_lines l ON l.document_id = d.id JOIN items i ON i.id = l.item_id "
            f"JOIN parties p ON p.id = d.party_id WHERE {SALES} {where} AND (%(one)s::uuid IS NULL OR p.id = %(one)s) "
            f"GROUP BY p.id HAVING sum({SIGN} * l.taxable) > 0 ORDER BY bought DESC",
            dates(rebate["starts"], rebate["ends"]) | {"name": rebate["scope_name"], "rebate": rebate_id, "one": party_id}).fetchall()
    for row in rows:
        rate = max((bp for amount, bp in rebate["slabs"] if row["bought"] >= amount), default=0)
        row["discount"] = divide(row["bought"] * rate, 10000 * 100) * 100
        row["next"] = next((amount - row["bought"] for amount, _ in rebate["slabs"] if row["bought"] < amount), None)
    return rebate | {"customers": rows}


@router.post("/api/rebates/{rebate_id}/give", status_code=204)
def give(rebate_id: UUID, body: Give, caller: Edit):
    if not caller.can("customers.limits.edit"):
        raise HTTPException(403, "Only someone who may change credit limits can lower dues like this")
    lock(caller, f"rebate:{rebate_id}")
    if caller.db.execute("SELECT 1 FROM party_entries WHERE id = %s", (body.id,)).fetchone():
        return
    found = reached(rebate_id, caller, body.party_id)
    if found["ends"] >= today():
        raise HTTPException(409, "Wait until the period is over")
    row = next(iter(found["customers"]), None)
    if not row or not row["discount"]:
        raise HTTPException(409, "This customer did not buy enough")
    if row["given"]:
        raise HTTPException(409, "This customer got the discount already")
    add_entry(caller, body.party_id, -row["discount"], "let_go", id=body.id, note=found["name"])
    caller.db.execute("INSERT INTO rebates_given VALUES (%s, %s, %s, %s)", (caller.business_id, rebate_id, body.party_id, body.id))
