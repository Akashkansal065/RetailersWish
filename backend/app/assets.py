"""Equipment, such as a fridge or a computer, that loses value every month. The jobs write the
journal entry for each month once it is over."""

from calendar import monthrange
from datetime import date, timedelta
from typing import Annotated, Literal
from uuid import UUID, uuid5

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, model_validator

from app.accounts import EXPENSE, Journal, JournalLine, add_journal, reverse_journal
from app.core import Caller, lock, locked_until, needs, one_store, refuse_locked, today, update
from app.fields import MAX_AMOUNT, Name
from app.money import EQUIPMENT, Expense, ExpenseTax, enter_expense, reverse_money
from app.taxes import divide, on_top

router = APIRouter()

See = Annotated[Caller, needs("money.accounts.view")]
Edit = Annotated[Caller, needs("money.accounts.edit")]
Amount = Annotated[int, Field(ge=0, le=MAX_AMOUNT)]

LISTING = (
    "SELECT a.*, a.lost_before + coalesce(s.lost, 0)::bigint AS lost, a.cost - a.lost_before - coalesce(s.lost, 0)::bigint AS worth, "
    "  s.last FROM assets a LEFT JOIN (SELECT asset_id, sum(amount) AS lost, max(month) AS last FROM asset_steps "
    "  GROUP BY asset_id) s ON s.asset_id = a.id "
)


class Asset(BaseModel):
    id: UUID
    name: Name
    bought: date
    cost: Annotated[Amount, Field(gt=0)]
    lost_before: Amount = 0
    scrap: Amount = 0
    method: Literal["line", "falling"]
    months: Annotated[int, Field(ge=1, le=600)] | None = None
    rate_bp: Annotated[int, Field(ge=1, le=10000)] | None = None
    starts: date
    paid_by: Literal["cash", "bank"] | None = None  # None when the purchase is in the books already
    tax: ExpenseTax | None = None  # the GST on its bill, on top of the cost

    @model_validator(mode="after")
    def fits_together(self):
        if (self.method == "line") != (self.months is not None) or (self.method == "falling") != (self.rate_bp is not None):
            raise ValueError("enter the months for equal amounts, or the yearly rate for a falling value")
        if self.scrap + self.lost_before > self.cost:
            raise ValueError("it cannot lose more than it cost")
        if self.bought.year < 2000:
            raise ValueError("the year is wrong")
        if self.tax and (not self.paid_by or self.tax.reverse):
            raise ValueError("GST is entered with the payment of the bill")
        self.starts = self.starts.replace(day=1)
        if self.starts < self.bought.replace(day=1):
            raise ValueError("it cannot lose value before it was bought")
        return self


@router.get("/api/assets")
def assets(caller: See):
    return caller.db.execute(LISTING + "WHERE NOT a.removed ORDER BY a.ended IS NOT NULL, a.name").fetchall()


class Dates(BaseModel):
    service_on: date | None = None
    warranty_until: date | None = None
    insured_until: date | None = None


@router.patch("/api/assets/{asset_id}/dates", status_code=204)
def set_dates(asset_id: UUID, body: Dates, caller: Edit):
    """The page of the day warns before each of them."""
    update(caller, "assets", asset_id, body)


@router.post("/api/assets", status_code=204)
def add_asset(body: Asset, caller: Edit):
    lock(caller, body.id)
    if caller.db.execute("SELECT 1 FROM assets WHERE id = %s", (body.id,)).fetchone():
        return
    if body.bought > today():
        raise HTTPException(422, "The date is in the future")
    values = body.model_dump(exclude={"paid_by", "tax"}) | {"business_id": caller.business_id}
    caller.db.execute(
        f"INSERT INTO assets ({', '.join(values)}) VALUES ({', '.join(['%s'] * len(values))})", list(values.values()))
    if body.paid_by:
        # Entered like any other bill, so that its GST is in the returns, and then moved to what the shop owns.
        gst = on_top(body.cost, body.tax.gst_bp, body.tax.interstate) if body.tax else None
        total = body.cost + (gst.cgst + gst.sgst + gst.igst if gst else 0)
        enter_expense(caller, one_store(caller), Expense(
            id=uuid5(body.id, "paid"), method=body.paid_by, amount=total, category=EQUIPMENT, note=f"Bought {body.name}"[:300],
            tax=body.tax, day=body.bought if body.paid_by == "bank" else None))
        day = body.bought if body.paid_by == "bank" else today()
        add_journal(caller, Journal(id=uuid5(body.id, "bought"), day=day, note=f"Bought {body.name}"[:300], lines=[
            JournalLine(account="equipment", amount=body.cost), JournalLine(account=EXPENSE + EQUIPMENT, amount=-body.cost)]))


def loss_of(asset: dict, month: date, worth: int, at_start: int) -> int:
    """What it loses in a month. "falling" takes a yearly rate from what it was worth in April,
    or when it was new. The last month takes what is left, so rounding never stays behind."""
    left = worth - asset["scrap"]
    if asset["method"] == "falling":
        return min(divide(at_start * asset["rate_bp"], 10000 * 12), left)
    whole = asset["cost"] - asset["lost_before"] - asset["scrap"]
    passed = (month.year - asset["starts"].year) * 12 + month.month - asset["starts"].month
    if passed >= asset["months"]:
        return left
    return min(divide(whole * (passed + 1), asset["months"]) - divide(whole * passed, asset["months"]), left)


def next_month(month: date) -> date:
    return (month + timedelta(days=32)).replace(day=1)


def lose_value(caller: Caller, until: date | None = None) -> int:
    """Write every month that is over. Running it twice changes nothing. A month that is
    already locked goes on the first open day."""
    lock(caller, "assets")
    done, until = 0, until or today()
    locked = locked_until(caller)
    for asset in caller.db.execute(LISTING + "WHERE a.ended IS NULL AND NOT a.removed FOR UPDATE OF a").fetchall():
        month = next_month(asset["last"]) if asset["last"] else asset["starts"]
        worth = asset["worth"]
        april = date(month.year if month.month >= 4 else month.year - 1, 4, 1)
        at_start = worth + caller.db.execute(
            "SELECT coalesce(sum(amount), 0)::bigint AS n FROM asset_steps WHERE asset_id = %s AND month >= %s",
            (asset["id"], april)).fetchone()["n"]
        while next_month(month) <= until and worth > asset["scrap"]:
            if month.month == 4:
                at_start = worth
            if (amount := loss_of(asset, month, worth, at_start)) <= 0:
                break
            last = month.replace(day=monthrange(month.year, month.month)[1])
            journal = add_journal(caller, Journal(
                id=uuid5(asset["id"], str(month)), day=max(last, locked + timedelta(days=1)) if locked else last,
                note=f"{asset['name']}, {month:%m-%Y}"[:300],
                lines=[JournalLine(account="depreciation", amount=amount), JournalLine(account="equipment", amount=-amount)]))
            caller.db.execute("INSERT INTO asset_steps VALUES (%s, %s, %s, %s, %s)",
                              (asset["id"], caller.business_id, month, amount, journal["id"]))
            worth, month, done = worth - amount, next_month(month), done + 1
    return done


class Gone(BaseModel):
    day: date
    amount: Amount = 0  # what the buyer paid
    method: Literal["cash", "bank"] = "bank"


@router.post("/api/assets/{asset_id}/gone", status_code=204)
def gone(asset_id: UUID, body: Gone, caller: Edit):
    """Sold or thrown away. The difference to what it was worth is a gain or a loss."""
    if body.day > today():
        raise HTTPException(422, "The date is in the future")
    refuse_locked(caller, body.day)
    lose_value(caller, body.day)
    found = caller.db.execute(LISTING + "WHERE a.id = %s AND NOT a.removed", (asset_id,)).fetchone()
    if not found:
        raise HTTPException(404, "Not found")
    if found["ended"]:
        return
    if body.day < found["bought"] or (found["last"] and body.day < next_month(found["last"])):
        raise HTTPException(422, "The date is before months that are already written")
    gain = body.amount - found["worth"]
    lines = [JournalLine(account=account, amount=amount) for account, amount in (
        (body.method, body.amount), ("equipment", -found["worth"]),
        ("other_income" if gain > 0 else "expense:Loss on equipment", -gain)) if amount]
    if lines:
        add_journal(caller, Journal(id=uuid5(asset_id, "gone"), day=body.day, note=f"{found['name']} sold or thrown away"[:300], lines=lines))
    caller.db.execute("UPDATE assets SET ended = %s WHERE id = %s", (body.day, asset_id))


@router.post("/api/assets/{asset_id}/remove", status_code=204)
def remove(asset_id: UUID, caller: Edit):
    """Entered by mistake. Everything it wrote in the books is cancelled with today's date."""
    lock(caller, "assets")
    if not caller.db.execute("UPDATE assets SET removed = true WHERE id = %s AND NOT removed", (asset_id,)).rowcount:
        raise HTTPException(404, "Not found")
    journals = [uuid5(asset_id, "bought"), uuid5(asset_id, "gone"), *(row["journal_id"] for row in caller.db.execute(
        "SELECT journal_id FROM asset_steps WHERE asset_id = %s ORDER BY month", (asset_id,)))]
    for one in caller.db.execute("SELECT * FROM journals WHERE id = ANY(%s) ORDER BY made_at", (journals,)).fetchall():
        reverse_journal(caller, one, uuid5(one["id"], "removed"))
    if paid := caller.db.execute("SELECT * FROM money_entries WHERE id = %s", (uuid5(asset_id, "paid"),)).fetchone():
        reverse_money(caller, paid)
