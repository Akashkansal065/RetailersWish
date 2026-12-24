"""Matching the bank's own statement with the books."""

from datetime import date, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StringConstraints

from app.accounts import Journal, JournalLine, add_journal, all_accounts
from app.core import Caller, every_store, lock, needs
from app.fields import MAX_AMOUNT, Note

router = APIRouter()

See = Annotated[Caller, needs("money.bank.view")]
Edit = Annotated[Caller, needs("money.bank.edit")]
CLOSE = timedelta(days=7)  # between the books and the bank

LINES = (
    "SELECT b.id, b.day, b.text, b.amount, coalesce(m.kind, 'open') AS state, "
    "       coalesce(m.entries, '{}') AS entries "
    "FROM bank_lines b LEFT JOIN LATERAL (SELECT kind, entries FROM bank_marks m "
    "  WHERE m.bank_line_id = b.id ORDER BY m.seq DESC LIMIT 1) m ON true WHERE b.account = %s "
)


def check_account(caller: Caller, account: str) -> None:
    found = all_accounts(caller).get(account)
    if not found or found["group"] != "bank" or account in ("cash", "safe"):
        raise HTTPException(404, "No such bank account")


def open_entries(caller: Caller, account: str) -> list[dict]:
    """What the books say went through the bank, and no statement line explains yet."""
    return caller.db.execute(
        "SELECT x.ref AS id, min((x.at AT TIME ZONE 'Asia/Kolkata')::date) AS day, "
        "  sum(x.amount)::bigint AS amount, max(x.source) AS source, "
        "  trim(max(coalesce(p.name, d.party_name, '')) || ' ' || max(x.note)) AS note, "
        "  max(coalesce(nullif(x.number, ''), d.number, '')) AS number "
        "FROM postings x LEFT JOIN documents d ON d.id::text = x.voucher "
        "LEFT JOIN party_entries e ON e.id::text = x.voucher LEFT JOIN crate_moves c ON c.id::text = x.voucher "
        "LEFT JOIN parties p ON p.id = coalesce(e.party_id, c.party_id) "
        "WHERE x.account = %(account)s AND NOT x.ref = ANY (ARRAY("
        f"  SELECT unnest(entries) FROM ({LINES.replace('%s', '%(account)s')}) l WHERE state = 'matched')) "
        "GROUP BY x.ref HAVING sum(x.amount) <> 0 ORDER BY 2, 1", {"account": account},
    ).fetchall()


def suggest(lines: list[dict], entries: list[dict]) -> None:
    """Add to each open line the entries with the same amount and a near date, nearest first."""
    for line in lines:
        line["suggestions"] = [
            one["id"] for one in sorted(entries, key=lambda one: abs(one["day"] - line["day"]))
            if one["amount"] == line["amount"] and abs(one["day"] - line["day"]) <= CLOSE
        ] if line["state"] == "open" else []


@router.get("/api/bank")
def bank(caller: See, account: str = "bank"):
    with every_store(caller):
        check_account(caller, account)
        entries = open_entries(caller, account)
        lines = caller.db.execute(LINES + "ORDER BY b.day DESC, b.at DESC, b.id", (account,)).fetchall()
        suggest(lines, entries)
        in_books = caller.db.execute(
            "SELECT coalesce(sum(amount), 0)::bigint AS n FROM postings WHERE account = %s", (account,)
        ).fetchone()["n"]
        known = all_accounts(caller).values()
    waiting = [one for one in lines if one["state"] == "open"]
    return {
        "accounts": [
            {"code": one["code"], "name": one["name"]} for one in known
            if one["group"] == "bank" and one["code"] not in ("cash", "safe") and one["active"]
        ],
        # What a line of the statement may be recorded as.
        "others": [{key: one[key] for key in ("code", "name", "group")} for one in known
                   if one["manual"] and one["active"] and one["code"] != account],
        "in_books": in_books,
        # The balance on the statement, if everything before the first line was in the books.
        "in_bank": in_books - sum(one["amount"] for one in entries) + sum(one["amount"] for one in waiting),
        "waiting": waiting, "done": [one for one in lines if one["state"] != "open"][:500],
        "entries": entries,
    }


class StatementLine(BaseModel):
    day: date
    text: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]
    amount: Annotated[int, Field(ge=-MAX_AMOUNT, le=MAX_AMOUNT)]


class Statement(BaseModel):
    account: str = "bank"
    lines: Annotated[list[StatementLine], Field(min_length=1, max_length=5000)]


@router.post("/api/bank/lines")
def add_statement(body: Statement, caller: Edit):
    """Lines that an earlier file already brought are left out, so files may overlap."""
    check_account(caller, body.account)
    lock(caller, f"bank:{body.account}")
    days = [line.day for line in body.lines]
    seen: dict[tuple, int] = {}
    for row in caller.db.execute(
        "SELECT day, text, amount FROM bank_lines WHERE account = %s AND day BETWEEN %s AND %s",
        (body.account, min(days), max(days)),
    ):
        seen[tuple(row.values())] = seen.get(tuple(row.values()), 0) + 1
    new = []
    for line in body.lines:
        key = (line.day, line.text, line.amount)
        if seen.get(key):
            seen[key] -= 1
        elif line.amount:
            new.append((caller.business_id, body.account, *key, caller.user_id))
    with caller.db.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO bank_lines (business_id, account, day, text, amount, user_id) "
            "VALUES (%s, %s, %s, %s, %s, %s)", new,
        )
    return {"added": len(new), "known": len(body.lines) - len(new)}


def find_line(caller: Caller, line_id: UUID) -> dict:
    row = caller.db.execute("SELECT account FROM bank_lines WHERE id = %s", (line_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Not found")
    lock(caller, f"bank:{row['account']}")
    return row | caller.db.execute(LINES + "AND b.id = %s", (row["account"], line_id)).fetchone()


def mark(caller: Caller, line_id: UUID, kind: str, entries: list[UUID] = ()) -> None:
    caller.db.execute(
        "INSERT INTO bank_marks (business_id, bank_line_id, kind, entries, user_id) "
        "VALUES (%s, %s, %s, %s, %s)",
        (caller.business_id, line_id, kind, list(entries), caller.user_id),
    )


class Mark(BaseModel):
    kind: Literal["matched", "open", "ignored"]
    entries: Annotated[list[UUID], Field(max_length=500)] = []


@router.post("/api/bank/lines/{line_id}/mark", status_code=204)
def mark_line(line_id: UUID, body: Mark, caller: Edit):
    line = find_line(caller, line_id)
    if (body.kind == "open") == (line["state"] == "open"):
        raise HTTPException(409, "Someone already changed this line. Reload the page.")
    if body.kind == "matched":
        with every_store(caller):
            entries = {one["id"]: one["amount"] for one in open_entries(caller, line["account"])}
        if not body.entries or not set(body.entries) <= set(entries):
            raise HTTPException(409, "An entry is unknown or already matched")
        if sum(entries[one] for one in set(body.entries)) != line["amount"]:
            raise HTTPException(422, "The entries do not add up to the amount on the statement")
    mark(caller, line_id, body.kind, list(set(body.entries)) if body.kind == "matched" else [])


@router.post("/api/bank/match")
def match_clear_ones(caller: Edit, account: str = "bank"):
    """Match every line that has one possible entry, when no other line could want it."""
    check_account(caller, account)
    lock(caller, f"bank:{account}")
    with every_store(caller):
        lines = caller.db.execute(LINES, (account,)).fetchall()
        suggest(lines, open_entries(caller, account))
    wanted = [one for line in lines for one in line["suggestions"]]
    clear = [
        line for line in lines
        if len(line["suggestions"]) == 1 and wanted.count(line["suggestions"][0]) == 1
    ]
    for line in clear:
        mark(caller, line["id"], "matched", line["suggestions"])
    return {"matched": len(clear)}


class Explain(BaseModel):
    id: UUID
    note: Note = ""
    # The other side of the entry: money that came in is a credit, so negative.
    lines: Annotated[list[JournalLine], Field(min_length=1, max_length=20)]


@router.post("/api/bank/lines/{line_id}/record", status_code=201)
def record_line(line_id: UUID, body: Explain, caller: Edit):
    """Write what a statement line was, such as bank charges or card money arriving."""
    line = find_line(caller, line_id)
    if line["state"] != "open":
        if line["entries"] == [body.id]:
            return {"id": body.id}
        raise HTTPException(409, "Someone already changed this line. Reload the page.")
    if any(one.account == line["account"] for one in body.lines):
        raise HTTPException(422, "Choose what the money was for")
    saved = add_journal(caller, Journal(
        id=body.id, day=line["day"], note=body.note or line["text"][:300],
        lines=[JournalLine(account=line["account"], amount=line["amount"]), *body.lines],
    ))
    # The main bank account's entries come from the money ledger, and others from the journal itself.
    mark(caller, line_id, "matched", [body.id])
    return saved
