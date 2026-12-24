"""The books as a file for TallyPrime: Import > Masters, then Import > Transactions.

Vouchers carry amounts only, without stock items. Each keeps the same REMOTEID in every
file, which Tally uses to recognise a voucher that it already has.
"""

from datetime import date
from typing import Annotated, Literal
from uuid import UUID
from xml.sax.saxutils import escape, quoteattr

from fastapi import APIRouter, Response

from app.accounts import all_accounts
from app.core import IST, Caller, between, every_store, needs

router = APIRouter()

PARENTS = {
    "bank": "Bank Accounts", "receivable": "Current Assets", "fixed": "Fixed Assets",
    "capital": "Capital Account", "loan": "Loans (Liability)", "payable": "Current Liabilities",
    "tax": "Duties & Taxes", "sales": "Sales Accounts", "income": "Indirect Incomes",
    "cost": "Purchase Accounts", "expense": "Indirect Expenses",
}
# Tally accepts receipts and payments only through cash or bank ledgers.
SPECIAL = {"cash": "Cash-in-Hand", "safe": "Cash-in-Hand", "upi": "Bank Accounts", "card": "Bank Accounts",
           "opening_stock": "Direct Expenses"}
MONEY = {"cash", "safe", "upi", "card", "bank"}
TYPES = {
    "sale": "Sales", "sale_return": "Credit Note", "sale_credit": "Credit Note", "sale_debit": "Debit Note",
    "purchase": "Purchase", "purchase_return": "Debit Note", "purchase_credit": "Debit Note",
    "purchase_debit": "Credit Note",
}


def ledgers(caller: Caller) -> tuple[dict, list[str]]:
    """Ledger names for accounts and for parties. In Tally no two may be the same."""
    masters, names, used = [], {}, {"profit & loss a/c"}

    def add(key, name: str, parent: str, more: str = "") -> None:
        name = " ".join(name.split()) or "No name"
        unique, number = name, 1
        while unique.lower() in used:
            number += 1
            unique = f"{name} ({number})"
        used.add(unique.lower())
        names[key] = unique
        masters.append(
            f"<LEDGER NAME={quoteattr(unique)} ACTION=\"Create\"><NAME.LIST><NAME>{escape(unique)}</NAME></NAME.LIST>"
            f"<PARENT>{escape(parent)}</PARENT>{more}</LEDGER>"
        )

    for code, one in all_accounts(caller).items():
        if code not in ("customers", "suppliers"):
            add(code, one["name"], SPECIAL.get(code) or PARENTS[one["group"]])
    parties = caller.db.execute(
        "SELECT id, kind, name, gstin, address FROM parties ORDER BY kind, name, id").fetchall()
    for one in parties:
        add(one["id"], one["name"], "Sundry Debtors" if one["kind"] == "customer" else "Sundry Creditors",
            "<ISBILLWISEON>No</ISBILLWISEON>"
            + (f"<PARTYGSTIN>{one['gstin']}</PARTYGSTIN>" if one["gstin"] else ""))
    return names, masters


def voucher_type(sources: set[str], lines: list[tuple]) -> str:
    for source in sources:
        if source in TYPES:
            return TYPES[source]
    money = sum(amount for _, code, amount in lines if code in MONEY)
    if all(code in MONEY for _, code, _ in lines):
        return "Contra"
    if "journal" in sources or "closing" in sources or not money:
        return "Journal"
    return "Receipt" if money > 0 else "Payment"


def envelope(report: str, messages: list[str]) -> str:
    return (
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<ENVELOPE><HEADER><TALLYREQUEST>Import Data</TALLYREQUEST></HEADER>"
        f"<BODY><IMPORTDATA><REQUESTDESC><REPORTNAME>{report}</REPORTNAME></REQUESTDESC><REQUESTDATA>\n"
        + "\n".join(f"<TALLYMESSAGE xmlns:UDF=\"TallyUDF\">{one}</TALLYMESSAGE>" for one in messages)
        + "\n</REQUESTDATA></IMPORTDATA></BODY></ENVELOPE>\n"
    )


@router.get("/api/reports/tally")
def tally(
    start: date, end: date, what: Literal["masters", "vouchers"],
    caller: Annotated[Caller, needs("reports.tally.view")],
):
    first, last = between(start, end)
    with every_store(caller):
        names, masters = ledgers(caller)
        rows = [] if what == "masters" else caller.db.execute(
            "SELECT voucher, source, at, account, amount, party_id, number, note FROM postings "
            "WHERE at >= %s AND at < %s ORDER BY at, voucher", (first, last),
        ).fetchall()
    if what == "masters":
        text = envelope("All Masters", masters)
    else:
        vouchers: dict[str, list[dict]] = {}
        for row in rows:
            vouchers.setdefault(row["voucher"], []).append(row)
        text = envelope("Vouchers", [one for key, group in vouchers.items() if (one := voucher(key, group, names))])
    return Response(text, media_type="application/xml", headers={
        "Content-Disposition": f'attachment; filename="tally-{what}-{start}-{end}.xml"',
    })


def voucher(key: str, rows: list[dict], names: dict) -> str:
    sums: dict[tuple, int] = {}
    for row in rows:
        place = (row["party_id"] or row["account"], row["account"])
        sums[place] = sums.get(place, 0) + row["amount"]
    lines = [(ledger, code, amount) for (ledger, code), amount in sums.items() if amount]
    if not lines:
        return ""
    lines.sort(key=lambda line: (not isinstance(line[0], UUID), line[2] > 0))
    kind = voucher_type({row["source"] for row in rows}, lines)
    first = min(rows, key=lambda row: not row["number"])
    party = next((names[ledger] for ledger, _, _ in lines if isinstance(ledger, UUID)), "")
    note = "; ".join(dict.fromkeys(row["note"] for row in rows if row["note"]))
    entries = "".join(
        f"<ALLLEDGERENTRIES.LIST><LEDGERNAME>{escape(names[ledger])}</LEDGERNAME>"
        f"<ISDEEMEDPOSITIVE>{'Yes' if amount > 0 else 'No'}</ISDEEMEDPOSITIVE>"
        # In this format Tally writes debits as negative amounts.
        f"<AMOUNT>{'-' if amount > 0 else ''}{abs(amount) // 100}.{abs(amount) % 100:02d}</AMOUNT>"
        "</ALLLEDGERENTRIES.LIST>"
        for ledger, _, amount in lines
    )
    return (
        f"<VOUCHER REMOTEID=\"retailerswish-{escape(key)}\" VCHTYPE=\"{kind}\" ACTION=\"Create\" OBJVIEW=\"Accounting Voucher View\">"
        f"<DATE>{first['at'].astimezone(IST):%Y%m%d}</DATE><VOUCHERTYPENAME>{kind}</VOUCHERTYPENAME>"
        + (f"<VOUCHERNUMBER>{escape(first['number'])}</VOUCHERNUMBER>" if first["number"] else "")
        + (f"<PARTYLEDGERNAME>{escape(party)}</PARTYLEDGERNAME>" if party else "")
        + "<PERSISTEDVIEW>Accounting Voucher View</PERSISTEDVIEW><ISINVOICE>No</ISINVOICE>"
        f"<NARRATION>{escape(note)}</NARRATION>{entries}</VOUCHER>"
    )
