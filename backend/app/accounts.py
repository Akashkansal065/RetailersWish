"""The books: accounts, journal entries, profit and loss, and the balance sheet.

Bills, payments and closings post themselves through the view "postings". Only what
no other screen records is entered here, such as money put in by the owner. The books
are for the whole business, whichever store is chosen.
"""

from collections import Counter
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID, uuid5

from fastapi import APIRouter, HTTPException
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, StringConstraints

from app.core import (
    IST,
    Caller,
    between,
    day_start,
    every_store,
    financial_year,
    fingerprint,
    lock,
    locked_until,
    needs,
    one_store,
    refuse_locked,
    today,
    update,
)
from app.documents import next_number
from app.fields import MAX_AMOUNT, Name, Note
from app.money import next_time, record

router = APIRouter()

See = Annotated[Caller, needs("money.accounts.view")]
Edit = Annotated[Caller, needs("money.accounts.edit")]

# group: (heading, side)
GROUPS = {
    "bank": ("Cash and bank", "asset"),
    "receivable": ("Money to receive", "asset"),
    "stock": ("Stock", "asset"),
    "fixed": ("Equipment and furniture", "asset"),
    "capital": ("Owner's money", "liability"),
    "loan": ("Loans", "liability"),
    "payable": ("Money to pay", "liability"),
    "tax": ("GST", "liability"),
    "sales": ("Sales", "income"),
    "income": ("Other income", "income"),
    "cost": ("Purchases", "expense"),
    "expense": ("Expenses", "expense"),
}
MONEY = ("cash", "upi", "card", "bank")
# account: (name, group, whether a journal entry may use it)
BUILT_IN = {
    "cash": ("Cash in the drawer", "bank", True),
    "safe": ("Cash taken out at closing", "bank", True),
    "bank": ("Bank", "bank", True),
    "upi": ("UPI money to arrive in the bank", "receivable", True),
    "card": ("Card money to arrive in the bank", "receivable", True),
    "customers": ("Customer dues", "receivable", False),
    "staff_advances": ("Advances to staff", "receivable", False),
    "equipment": ("Equipment and furniture", "fixed", True),
    "capital": ("Owner's money put in", "capital", True),
    "drawings": ("Owner's money taken out", "capital", True),
    "opening": ("Balances from before this software", "capital", True),
    "loans": ("Loans taken", "loan", True),
    "suppliers": ("Supplier dues", "payable", False),
    "salaries_due": ("Salaries to pay", "payable", False),
    "pf_due": ("PF to deposit", "payable", True),
    "esi_due": ("ESI to deposit", "payable", True),
    "ptax_due": ("Professional tax to deposit", "payable", True),
    "tds_due": ("Income tax (TDS) to deposit", "payable", True),
    "unbilled": ("Goods that came without a bill", "payable", False),
    "vouchers": ("Store credit and gift vouchers", "payable", False),
    "crate_deposits": ("Deposits for crates and bottles", "payable", False),
    "clearing": ("Bills that do not add up", "payable", False),
    "out_cgst": ("CGST on sales", "tax", True),
    "out_sgst": ("SGST on sales", "tax", True),
    "out_igst": ("IGST on sales", "tax", True),
    "in_cgst": ("CGST on purchases", "tax", True),
    "in_sgst": ("SGST on purchases", "tax", True),
    "in_igst": ("IGST on purchases", "tax", True),
    "gst_on_way": ("GST on goods between stores", "tax", False),
    "reverse_due": ("GST to pay under reverse charge", "tax", True),
    "sales": ("Sales", "sales", False),
    "other_income": ("Other income", "income", True),
    "purchases": ("Purchases", "cost", False),
    "opening_stock": ("Stock from before this software", "cost", False),
    "staff_funds": ("PF and ESI paid by the shop", "expense", True),
    "bank_charges": ("Bank and card charges", "expense", True),
    "interest": ("Interest paid", "expense", True),
    "depreciation": ("Depreciation", "expense", True),
    "cash_short": ("Cash short at closing", "expense", True),
    "points": ("Loyalty points used", "expense", False),
    "round_off": ("Rounding", "expense", False),
    "let_go": ("Dues let go", "expense", False),
    "expense:GST that cannot be claimed": ("GST that cannot be claimed", "expense", True),
}
EXPENSE = "expense:"


def all_accounts(caller: Caller) -> dict[str, dict]:
    """Every account by its code. Each category of expenses is an account too."""
    found = {
        code: {"code": code, "name": name, "group": group, "manual": manual, "own": False, "active": True}
        for code, (name, group, manual) in BUILT_IN.items()
    }
    for row in caller.db.execute(
        "SELECT DISTINCT category FROM money_entries WHERE kind = 'expense' "
        "  AND category NOT IN ('Cash taken by owner', 'Cash put in the bank') UNION "
        "SELECT substr(account, 9) FROM journal_lines WHERE account LIKE 'expense:%' UNION "
        "SELECT 'Salaries' WHERE EXISTS (SELECT FROM payslips) ORDER BY 1"
    ):
        code = EXPENSE + row["category"]
        found[code] = {"code": code, "name": row["category"], "group": "expense", "manual": True,
                       "own": False, "active": True}
    for row in caller.db.execute("SELECT id, name, grp, active FROM accounts ORDER BY name"):
        found[str(row["id"])] = {
            "code": str(row["id"]), "name": row["name"], "group": row["grp"], "manual": True,
            "own": True, "active": row["active"],
        }
    return found


EARLIER = date(1900, 1, 1)  # stands for everything before the month in which the shop was opened here
# Stock from before this software. Its cost can become known later, so its sums are never kept.
FROM_BEFORE = "x.source = 'opening' AND x.ref IN (SELECT id FROM stock_moves WHERE kind = 'opening')"


def month_of(moment: datetime) -> date:
    return moment.astimezone(IST).date().replace(day=1)


def month_after(month: date) -> date:
    return (month + timedelta(days=32)).replace(day=1)


def balances(caller: Caller, before: datetime, since: datetime | None = None) -> dict[str, int]:
    """The sum of each account in every store, debits less credits. Finished months are added up
    once and kept in account_months, so that old years cost no time."""
    opened = month_of(caller.db.execute("SELECT created_at FROM businesses").fetchone()["created_at"])
    first = opened if since is None else max(opened, month_of(since) if day_start(month_of(since)) == since else month_after(month_of(since)))
    # A month counts as finished a day later, when every request that began in it is over.
    last = min(month_of(before), month_of(datetime.now(UTC) - timedelta(days=1)))
    found: Counter[str] = Counter()
    if last < first or (last == first and since is not None):
        found.update(added_up(caller, since, before))
    else:
        for amounts in finished_months(caller, first, last, opened if since is None else None):
            found.update(amounts)
        if since is not None and since < day_start(first):
            found.update(added_up(caller, since, day_start(first)))
        if day_start(last) < before:
            found.update(added_up(caller, day_start(last), before))
    stock = caller.db.execute(  # the same sum as in "postings"
        "SELECT coalesce(sum(round(m.qty * coalesce(m.cost, (SELECT n.cost FROM stock_moves n WHERE n.business_id = m.business_id "
        "    AND n.item_id = m.item_id AND n.cost IS NOT NULL ORDER BY n.at LIMIT 1), i.cost, 0) / 1000.0)), 0)::bigint AS n "
        "FROM stock_moves m JOIN items i ON i.id = m.item_id WHERE m.kind = 'opening' "
        "AND m.at < %(before)s AND (%(since)s::timestamptz IS NULL OR m.at >= %(since)s)", {"before": before, "since": since}).fetchone()["n"]
    found.update({"opening_stock": stock, "opening": -stock})
    return {account: amount for account, amount in found.items() if amount}


def added_up(caller: Caller, since: datetime | None, before: datetime) -> dict[str, int]:
    return {row["account"]: row["amount"] for row in caller.db.execute(
        f"SELECT account, sum(amount)::bigint AS amount FROM postings x WHERE NOT ({FROM_BEFORE}) "
        "AND at < %(before)s AND (%(since)s::timestamptz IS NULL OR at >= %(since)s) GROUP BY account", {"before": before, "since": since})}


def finished_months(caller: Caller, first: date, last: date, opened: date | None) -> list[dict[str, int]]:
    """The sums from the month first up to, but without, the month last. With opened also of everything before it."""
    wanted = [EARLIER] if opened else []
    while first < last:
        wanted.append(first)
        first = month_after(first)
    kept = {row["month"]: row["amounts"] for row in caller.db.execute(
        "SELECT month, amounts FROM account_months WHERE month = ANY(%s)", (wanted,))}
    if missing := [month for month in wanted if month not in kept]:
        # A row for an old month waits for this lock, and then takes the sums away. When such a row is just
        # being saved, the lock is not free, and the sums are not kept.
        safe = caller.db.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(%s, 0)) AS ok",
                                 (f"{caller.business_id}:account months",)).fetchone()["ok"]
        fresh: dict[date, dict[str, int]] = {month: {} for month in missing}
        starts = [month for month in missing if month != EARLIER]
        for row in caller.db.execute(
            "SELECT CASE WHEN at < %(opened)s THEN %(earlier)s ELSE date_trunc('month', at AT TIME ZONE 'Asia/Kolkata')::date END AS month, "
            f"  account, sum(amount)::bigint AS amount FROM postings x WHERE NOT ({FROM_BEFORE}) AND at < %(end)s "
            "AND (%(start)s::timestamptz IS NULL OR at >= %(start)s) GROUP BY 1, 2",
            {"opened": opened and day_start(opened), "earlier": EARLIER, "end": day_start(month_after(max(starts)) if starts else opened),
             "start": None if EARLIER in fresh else day_start(min(starts))},
        ):
            if row["month"] in fresh:
                fresh[row["month"]][row["account"]] = row["amount"]
        if safe:
            caller.db.cursor().executemany(
                "INSERT INTO account_months (business_id, month, amounts) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                [(caller.business_id, month, Jsonb(amounts)) for month, amounts in fresh.items()])
        kept |= fresh
    return list(kept.values())


def stock_value(caller: Caller, before: datetime) -> int:
    """Stock at its average cost at that moment. Goods between two stores still count.

    Starts from what is there now and takes off what moved since, so a recent day
    does not need years of movements.
    """
    cost = "coalesce(i.avg_cost, i.cost)"
    if before <= datetime.now(UTC):
        cost = (
            "coalesce((SELECT coalesce(n.avg_cost, n.cost) FROM stock_moves n "
            "  WHERE n.business_id = i.business_id AND n.item_id = i.id AND n.at < %(before)s "
            f"    AND coalesce(n.avg_cost, n.cost) IS NOT NULL ORDER BY n.at DESC LIMIT 1), {cost})"
        )
    return caller.db.execute(
        f"SELECT coalesce(sum(round(q.qty * {cost} / 1000.0)), 0)::bigint AS n FROM ("
        "  SELECT item_id, sum(qty) AS qty FROM (SELECT item_id, qty FROM stock_totals "
        "    UNION ALL SELECT item_id, -qty FROM stock_moves WHERE at >= %(before)s "
        "    UNION ALL SELECT l.item_id, l.qty FROM transfer_lines l "
        "      JOIN transfers t ON t.id = l.transfer_id WHERE t.at < %(before)s "
        "      AND NOT EXISTS (SELECT FROM transfer_receipts r WHERE r.transfer_id = t.id "
        "        AND r.at < %(before)s)) x GROUP BY item_id HAVING sum(qty) > 0) q "
        "JOIN items i ON i.id = q.item_id", {"before": before},
    ).fetchone()["n"]


# ---- Accounts ----


@router.get("/api/accounts")
def accounts(caller: See, day: date | None = None):
    """Every account with its balance at the end of a day. This is also the trial balance."""
    before = day_start((day or today()) + timedelta(days=1))
    with every_store(caller):
        amounts = balances(caller, before)
        return {
            "groups": {key: {"name": name, "side": side} for key, (name, side) in GROUPS.items()},
            "accounts": [
                account | {"balance": amounts.get(code, 0)}
                for code, account in all_accounts(caller).items()
            ],
        }


@router.get("/api/account-entries")
def account_entries(code: Annotated[str, Field(max_length=200)], start: date, end: date, caller: See):
    first, last = between(start, end)
    with every_store(caller):
        if code not in (known := all_accounts(caller)):
            raise HTTPException(404, "No such account")
        opening = balances(caller, first).get(code, 0)
        entries = caller.db.execute(
            "SELECT x.at, x.source, x.ref, x.amount, x.note, coalesce(nullif(x.number, ''), d.number, '') "
            "  AS number, coalesce(p.name, d.party_name, '') AS party "
            "FROM postings x LEFT JOIN documents d ON d.id::text = x.voucher "
            "LEFT JOIN parties p ON p.id = x.party_id "
            "WHERE x.account = %s AND x.at >= %s AND x.at < %s ORDER BY x.at, x.voucher LIMIT 5001",
            (code, first, last),
        ).fetchall()
    if len(entries) > 5000:
        raise HTTPException(422, "More than 5,000 entries. Choose a shorter period.")
    return known[code] | {
        "opening": opening, "entries": entries, "closing": opening + sum(one["amount"] for one in entries),
    }


class NewAccount(BaseModel):
    id: UUID
    name: Name
    group: Literal["bank", "receivable", "fixed", "capital", "loan", "payable", "income", "expense"]


class AccountEdit(BaseModel):
    name: Name = None
    active: bool = None


def refuse_same_name(caller: Caller, name: str) -> None:
    if name.lower() in {one["name"].lower() for one in all_accounts(caller).values() if not one["own"]}:
        raise HTTPException(409, "There is already an account with this name")


@router.post("/api/accounts", status_code=204)
def add_account(body: NewAccount, caller: Edit):
    lock(caller, body.id)
    if caller.db.execute("SELECT 1 FROM accounts WHERE id = %s", (body.id,)).fetchone():
        return
    refuse_same_name(caller, body.name)
    try:
        caller.db.execute(
            "INSERT INTO accounts (id, business_id, name, grp) VALUES (%s, %s, %s, %s)",
            (body.id, caller.business_id, body.name, body.group),
        )
    except UniqueViolation:
        raise HTTPException(409, "There is already an account with this name") from None


@router.patch("/api/accounts/{account_id}", status_code=204)
def edit_account(account_id: UUID, body: AccountEdit, caller: Edit):
    if body.name:
        refuse_same_name(caller, body.name)
    try:
        update(caller, "accounts", account_id, body)
    except UniqueViolation:
        raise HTTPException(409, "There is already an account with this name") from None


# ---- Journal entries ----


class JournalLine(BaseModel):
    account: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=130)]
    amount: Annotated[int, Field(ge=-MAX_AMOUNT, le=MAX_AMOUNT)]  # a debit is positive


class Journal(BaseModel):
    id: UUID
    day: date
    note: Note = ""
    lines: Annotated[list[JournalLine], Field(min_length=2, max_length=60)]


def check_sums(lines: list[JournalLine]) -> None:
    if sum(line.amount for line in lines) or not all(line.amount for line in lines):
        raise HTTPException(422, "The debits and credits must be the same, and no line may be empty")


def check_accounts(caller: Caller, lines: list[JournalLine]) -> None:
    known = all_accounts(caller)
    for line in lines:
        account = known.get(line.account)
        new_category = line.account.startswith(EXPENSE) and len(line.account) > len(EXPENSE)
        if not (new_category or (account and account["manual"] and account["active"])):
            raise HTTPException(422, f"{account['name'] if account else 'An account'} cannot be used here")


def add_journal(caller: Caller, body: Journal, reverses: UUID | None = None) -> dict:
    request_hash = fingerprint(body)
    lock(caller, body.id)
    old = caller.db.execute(
        "SELECT id, number, request_hash FROM journals WHERE id = %s", (body.id,)
    ).fetchone()
    if old:
        if old.pop("request_hash") != request_hash:
            raise HTTPException(409, "Something different was already saved with this ID")
        return old
    check_sums(body.lines)
    refuse_locked(caller, body.day)
    if body.day > today() or body.day.year < 2000:
        raise HTTPException(422, "The date is wrong")
    if not reverses:
        check_accounts(caller, body.lines)
    # An entry for an earlier day sits in the middle of that day.
    at = datetime.now(UTC) if body.day == today() else day_start(body.day) + timedelta(hours=12)
    number = next_number(caller, "J", at)
    caller.db.execute(
        "INSERT INTO journals (id, business_id, number, at, note, reverses, user_id, request_hash) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
        (body.id, caller.business_id, number, at, body.note, reverses, caller.user_id, request_hash),
    )
    with caller.db.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO journal_lines VALUES (%s, %s, %s, %s, %s)",
            [(caller.business_id, body.id, place, line.account, line.amount)
             for place, line in enumerate(body.lines, start=1)],
        )
    # The drawer and the day book must know about money that moved.
    for line in body.lines:
        if line.account in MONEY:
            record(caller, one_store(caller), line.account, line.amount, "journal",
                   note=body.note or number, journal_id=body.id, at=at)
    return {"id": body.id, "number": number}


@router.get("/api/journals")
def journals(start: date, end: date, caller: See):
    names = {code: one["name"] for code, one in all_accounts(caller).items()}
    rows = caller.db.execute(
        "SELECT j.id, j.number, j.at, j.note, j.reverses, u.name AS by, "
        "  EXISTS (SELECT FROM journals r WHERE r.reverses = j.id) AS cancelled, "
        "  json_agg(json_build_object('account', l.account, 'amount', l.amount) ORDER BY l.line) AS lines "
        "FROM journals j JOIN users u ON u.id = j.user_id JOIN journal_lines l ON l.journal_id = j.id "
        "WHERE j.at >= %s AND j.at < %s GROUP BY j.id, u.name ORDER BY j.at DESC, j.made_at DESC",
        between(start, end),
    ).fetchall()
    for row in rows:
        for line in row["lines"]:
            line["name"] = names.get(line["account"], line["account"].removeprefix(EXPENSE))
    return rows


@router.post("/api/journals", status_code=201)
def new_journal(body: Journal, caller: Edit):
    return add_journal(caller, body)


class Cancel(BaseModel):
    id: UUID  # of the entry that cancels


@router.post("/api/journals/{journal_id}/cancel", status_code=204)
def cancel_journal(journal_id: UUID, body: Cancel, caller: Edit):
    lock(caller, journal_id)
    old = caller.db.execute(
        "SELECT j.*, EXISTS (SELECT FROM journals r WHERE r.reverses = j.id) AS cancelled "
        "FROM journals j WHERE id = %s", (journal_id,),
    ).fetchone()
    if not old:
        raise HTTPException(404, "Not found")
    if old["cancelled"]:
        return
    if old["reverses"]:
        raise HTTPException(409, "This entry already cancels another one")
    assets = [row["id"] for row in caller.db.execute("SELECT id FROM assets")]
    if journal_id in {uuid5(one, what) for one in assets for what in ("bought", "gone")} or caller.db.execute(
        "SELECT 1 FROM asset_steps WHERE journal_id = %s", (journal_id,)).fetchone():
        raise HTTPException(409, "This entry belongs to the list of equipment. Remove or change it there.")
    reverse_journal(caller, old, body.id)


def reverse_journal(caller: Caller, old: dict, new_id: UUID) -> None:
    journal_id = old["id"]
    if caller.db.execute(
        "SELECT 1 FROM (SELECT DISTINCT ON (bank_line_id) kind, entries FROM bank_marks "
        "  ORDER BY bank_line_id, seq DESC) m WHERE kind = 'matched' AND %s = ANY (entries)",
        (journal_id,),
    ).fetchone():
        raise HTTPException(409, "This entry is matched with the bank statement. Undo that first.")
    lines = caller.db.execute(
        "SELECT account, -amount AS amount FROM journal_lines WHERE journal_id = %s ORDER BY line",
        (journal_id,),
    ).fetchall()
    # It goes back to the store it came from, whichever one is chosen now.
    with every_store(caller):
        store = caller.db.execute(
            "SELECT store_id FROM money_entries WHERE journal_id = %s LIMIT 1", (journal_id,)
        ).fetchone()
    before = caller.store
    caller.store = store["store_id"] if store else before
    add_journal(
        caller, Journal(id=new_id, day=today(), note=f"Cancels {old['number']}",
                        lines=[JournalLine(**line) for line in lines]), journal_id,
    )
    caller.store = before


# ---- Entries that repeat every month ----


class RepeatingJournal(BaseModel):
    id: UUID
    note: Annotated[Note, Field(min_length=1)]
    lines: Annotated[list[JournalLine], Field(min_length=2, max_length=60)]
    day: Annotated[int, Field(ge=1, le=31)]
    after: date | None = None  # The one of this day was made by hand.


@router.get("/api/repeating-journals")
def repeating_journals(caller: See):
    """Those that go on, and those that stopped by themselves because something was wrong."""
    names = {code: one["name"] for code, one in all_accounts(caller).items()}
    rows = caller.db.execute(
        "SELECT id, note, lines, day, next_on, active, problem FROM repeating_journals WHERE active OR problem <> '' ORDER BY active, next_on, note").fetchall()
    for row in rows:
        for line in row["lines"]:
            line["name"] = names.get(line["account"], line["account"].removeprefix(EXPENSE))
    return rows


@router.post("/api/repeating-journals", status_code=204)
def add_repeating_journal(body: RepeatingJournal, caller: Edit):
    """The first one enters itself on the next such day, today included."""
    check_sums(body.lines)
    check_accounts(caller, body.lines)
    store = one_store(caller) if any(line.account in MONEY for line in body.lines) else None
    caller.db.execute(
        "INSERT INTO repeating_journals (id, business_id, store_id, note, lines, day, next_on, user_id) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
        (body.id, caller.business_id, store, body.note, Jsonb([line.model_dump() for line in body.lines]), body.day,
         next_time(body.day, max(body.after or date.min, today() - timedelta(days=1))), caller.user_id))


@router.post("/api/repeating-journals/{journal_id}/stop", status_code=204)
def stop_repeating_journal(journal_id: UUID, caller: Edit):
    if not caller.db.execute("UPDATE repeating_journals SET active = false, problem = '' WHERE id = %s", (journal_id,)).rowcount:
        raise HTTPException(404, "Not found")


def enter_journals(caller: Caller) -> int:
    """Enter what has come due. The jobs run this, and running it twice changes nothing."""
    due = caller.db.execute("SELECT * FROM repeating_journals WHERE active AND next_on <= %s FOR UPDATE", (today(),)).fetchall()
    for one in due:
        day, before, problem = one["next_on"], caller.store, ""
        caller.store = one["store_id"]
        try:
            with caller.db.transaction():
                while day <= today():  # After a pause every month that was missed is entered.
                    add_journal(caller, Journal(id=uuid5(one["id"], str(day)), day=day, note=one["note"], lines=one["lines"]))
                    day = next_time(one["day"], day)
        except HTTPException as error:  # Such as an account that was closed, or a month that is locked.
            problem, day = str(error.detail), one["next_on"]
        caller.store = before
        caller.db.execute("UPDATE repeating_journals SET next_on = %s, active = %s, problem = %s WHERE id = %s", (day, not problem, problem, one["id"]))
    return len(due)


# ---- Locking finished months ----


class Lock(BaseModel):
    until: date | None  # None opens every month


@router.get("/api/books-lock")
def books_lock(caller: Annotated[Caller, needs(
    "money.accounts.view", "reports.books.view", "purchases.bills.edit",
)]):
    return {"until": locked_until(caller)}


@router.post("/api/books-lock", status_code=204)
def lock_books(body: Lock, caller: Annotated[Caller, needs("money.lock.edit")]):
    """After this, nothing can be entered in the books up to that day. The change history
    shows who locked or opened a month."""
    if body.until and body.until >= today():
        raise HTTPException(422, "Only days that are over can be locked")
    caller.db.execute("UPDATE businesses SET locked_until = %s", (body.until,))


# ---- Profit and loss, and the balance sheet ----


@router.get("/api/reports/books")
def books(start: date, end: date, caller: Annotated[Caller, needs("reports.books.view")]):
    """Profit and loss for a period, and the balance sheet at its end."""
    first, last = between(start, end)
    year = int(f"20{financial_year(day_start(end))[:2]}")
    year_start = day_start(date(year, 4, 1))
    with every_store(caller):
        known = all_accounts(caller)
        period, until = balances(caller, last, first), balances(caller, last)
        stock = {"start": stock_value(caller, first), "end": stock_value(caller, last)}
        this_year = profit(known, balances(caller, last, year_start), stock_value(caller, year_start), stock["end"])
    ever = profit(known, until, 0, stock["end"])

    def rows(amounts: dict, sign: int, *groups: str) -> list[dict]:
        return [
            {"code": code, "name": known[code]["name"], "group": known[code]["group"], "amount": sign * amounts[code]}
            for code in known if code in amounts and known[code]["group"] in groups
        ]

    money = rows(until, 1, "bank", "receivable", "fixed")
    owed = rows(until, -1, "capital", "loan", "payable", "tax")
    return {
        "profit_and_loss": {
            "sales": rows(period, -1, "sales"), "income": rows(period, -1, "income"),
            "cost": rows(period, 1, "cost"), "expenses": rows(period, 1, "expense"),
            "opening_stock": stock["start"], "closing_stock": stock["end"],
            "gross_profit": profit(known, {
                code: amount for code, amount in period.items() if known[code]["group"] in ("sales", "cost")
            }, stock["start"], stock["end"]),
            "net_profit": profit(known, period, stock["start"], stock["end"]),
        },
        "balance_sheet": {
            "assets": [*money, {"code": None, "name": "Stock", "group": "stock", "amount": stock["end"]}],
            "liabilities": [
                *owed,
                {"code": None, "name": "Profit of earlier years", "group": "capital", "amount": ever - this_year},
                {"code": None, "name": "Profit of this year", "group": "capital", "amount": this_year},
            ],
        },
        "unknown_cost": caller.db.execute(
            "SELECT count(*) AS n FROM items i WHERE cost IS NULL AND NOT is_service "
            "AND EXISTS (SELECT FROM stock_moves m WHERE m.item_id = i.id)"
        ).fetchone()["n"],
    }


def profit(known: dict, amounts: dict[str, int], stock_before: int, stock_after: int) -> int:
    earned = -sum(
        amount for code, amount in amounts.items()
        if GROUPS[known[code]["group"]][1] in ("income", "expense")
    )
    return earned + stock_after - stock_before


SeeBooks = Annotated[Caller, needs("reports.books.view")]


@router.get("/api/reports/cash-flow")
def cash_flow(start: date, end: date, caller: SeeBooks):
    """Where money came from and where it went. Money is cash, banks, and UPI and card payments
    that are still to arrive. For every voucher that moved money it shows the other side, so the
    parts always add up to what the money changed by."""
    first, last = between(start, end)
    with every_store(caller):
        known = all_accounts(caller)
        money = [code for code, one in known.items() if one["group"] == "bank" or code in MONEY]
        rows = caller.db.execute(
            "WITH period AS (SELECT * FROM postings WHERE at >= %(first)s AND at < %(last)s), "
            "moved AS (SELECT voucher FROM period WHERE account = ANY(%(money)s) GROUP BY voucher HAVING sum(amount) <> 0) "
            "SELECT account, -sum(amount)::bigint AS amount FROM period JOIN moved USING (voucher) "
            "WHERE NOT account = ANY(%(money)s) GROUP BY account HAVING sum(amount) <> 0",
            {"first": first, "last": last, "money": money}).fetchall()
        before, after = (sum(amount for code, amount in balances(caller, at).items() if code in money) for at in (first, last))
    parts = [{"code": row["account"], "name": known[row["account"]]["name"], "group": known[row["account"]]["group"],
              "amount": row["amount"]} for row in rows]
    return {"before": before, "after": after, "parts": sorted(parts, key=lambda one: -abs(one["amount"]))}


@router.get("/api/reports/months")
def months(caller: SeeBooks, end: date | None = None):
    """Profit and loss for each of twelve months."""
    month = (end or today()).replace(day=1)
    starts = [month]
    while len(starts) < 12:
        starts.append((starts[-1] - timedelta(days=1)).replace(day=1))
    found = []
    with every_store(caller):
        known = all_accounts(caller)
        stock_after = None
        for one in starts:
            first, last = day_start(one), day_start((one + timedelta(days=32)).replace(day=1))
            amounts = balances(caller, last, first)
            if stock_after is None:
                stock_after = stock_value(caller, last)
            stock_before = stock_value(caller, first)

            def total(*groups, amounts=amounts):
                return sum(amount for code, amount in amounts.items() if known[code]["group"] in groups)
            found.append({
                "month": one, "sales": -total("sales"), "cost": total("cost") + stock_before - stock_after,
                "income": -total("income"), "expenses": total("expense"),
                "profit": profit(known, amounts, stock_before, stock_after)})
            stock_after = stock_before
    return found[::-1]
