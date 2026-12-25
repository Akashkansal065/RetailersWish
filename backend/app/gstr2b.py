"""Matching supplier bills with GSTR-2B, the list of what suppliers reported to the GST portal.

The shop downloads the JSON file from the portal every month. Its tax can be claimed only
for bills on that list. Accepting or rejecting a bill happens on the portal itself, so a
choice made here is only the shop's own list of what to do there.
"""

import json
import re
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.core import IST, Caller, every_store, financial_year, needs, today
from app.fields import MAX_AMOUNT, Note
from app.money import NOT_CANCELLED
from app.registrations import chosen, registrations
from app.sheets import read_file

router = APIRouter()

See = Annotated[Caller, needs("purchases.gst.view")]
Edit = Annotated[Caller, needs("purchases.gst.edit")]

MOST = 25_000_000  # bytes
CLOSE = 100  # paise. Suppliers round each tax in their own way.
NEAR = timedelta(days=45)  # between the two dates, when only the amounts agree
TAXES = ("cgst", "sgst", "igst")
REASONS = {
    "P": "The place of supply is another state than the shop's",
    "C": "The supplier reported it after the last date for claiming",
}
# Sections of the file, where their documents are, and the names of the number fields.
SECTIONS = {
    "b2b": ("inv", "inum", None), "b2ba": ("inv", "inum", "oinum"),
    "cdnr": ("nt", "ntnum", None), "cdnra": ("nt", "ntnum", "ontnum"),
}
# The shop's own documents that each kind on the portal can belong to.
OURS = {"bill": ("purchase", "expense", "transfer"), "credit": ("purchase_return", "purchase_credit"), "debit": ("purchase_debit",)}


# ---- Reading the file ----


def paise(value) -> int:
    amount = round(Decimal(str(value or 0)) * 100)
    if abs(amount) > MAX_AMOUNT:
        raise ValueError("an amount is too large")
    return amount


def taxes(entry: dict) -> dict:
    """The sums of a document. Some files give them only for each GST rate."""
    parts = [entry] if "txval" in entry else entry.get("items") or []
    return {
        to: sum(paise(part.get(name)) for part in parts)
        for to, name in (("taxable", "txval"), *((tax, tax) for tax in (*TAXES, "cess")))
    }


def read_portal_file(data: bytes) -> dict:
    try:
        whole = json.loads(data.decode("utf-8-sig"), parse_float=Decimal)
        found = whole
        while "data" in found:  # Software that fetches the list wraps it once more.
            found = found["data"]
        period = str(found["rtnprd"])
        month = date(int(period[2:]), int(period[:2]), 1)
        sections = found.get("docdata")
        if sections is None:
            if "docsumm" in found:
                raise HTTPException(
                    422, "This file has only totals for each supplier. On the portal, download the "
                    "file with the document details."
                )
            sections = {}
        rows = []
        for section, (inside, number, before) in SECTIONS.items():
            for supplier in sections.get(section) or []:
                for entry in supplier.get(inside) or []:
                    rows.append({
                        "kind": "bill" if inside == "inv" else "debit" if entry.get("typ") == "D" else "credit",
                        "gstin": str(supplier["ctin"]).upper(), "supplier": str(supplier.get("trdnm") or "")[:200],
                        "number": str(entry[number])[:60],
                        "day": datetime.strptime(entry["dt"], "%d-%m-%Y").date(),
                        "replaces": str(entry[before])[:60] if before else None,
                        **taxes(entry), "total": paise(entry.get("val")),
                        "claimable": entry.get("itcavl", "Y") == "Y",
                        "reason": REASONS.get(entry.get("rsn"), ""), "reverse": entry.get("rev") == "Y",
                    })
        return {
            "gstin": str(found.get("gstin") or "").upper(), "month": month, "rows": rows,
            "made_on": str(found.get("gendt") or "")[:20],
        }
    except (UnicodeDecodeError, KeyError, TypeError, AttributeError, ValueError, InvalidOperation, RecursionError):
        raise HTTPException(
            422, "This is not a GSTR-2B file. On the GST portal, open the return dashboard, choose "
            "the month and GSTR-2B, and download the JSON file."
        ) from None


@router.post("/api/gst-match/files", status_code=201)
async def upload(request: Request, caller: Edit, add: bool = False):
    """A new file replaces the earlier ones of its month. With add it is one more part,
    because the portal splits a long list over several files."""
    data = await read_file(request, MOST)
    return await run_in_threadpool(save_file, caller, data, add)


def save_file(caller: Caller, data: bytes, add: bool) -> dict:
    found = read_portal_file(data)
    ours = [one["gstin"] for one in registrations(caller)]
    if not ours:
        raise HTTPException(422, "First enter the shop's GSTIN in Business details")
    if found["gstin"] not in ours:
        raise HTTPException(422, f"This file is for {found['gstin'] or 'another GSTIN'}, and the shop's GSTIN is {' or '.join(ours)}")
    file_id = uuid4()
    caller.db.execute(
        "INSERT INTO gst_files (id, business_id, month, adds, made_on, user_id, gstin) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (file_id, caller.business_id, found["month"], add, found["made_on"], caller.user_id, found["gstin"] if len(ours) > 1 else None),
    )
    if found["rows"]:
        columns = list(found["rows"][0])
        with caller.db.cursor() as cursor:
            cursor.executemany(
                f"INSERT INTO gst_file_rows (business_id, file_id, row, {', '.join(columns)}) "
                f"VALUES (%s, %s, %s, {', '.join(['%s'] * len(columns))})",
                [(caller.business_id, file_id, place, *(row[one] for one in columns))
                 for place, row in enumerate(found["rows"], start=1)],
            )
    return {"month": found["month"], "gstin": found["gstin"], "documents": len(found["rows"])}


# ---- Matching ----

# File f belongs to this GSTIN and still counts: no later file of its month replaced it.
FOR = "(%(own)s::text IS NULL OR {0}.gstin = %(own)s OR ({0}.gstin IS NULL AND %(main)s))".format
CURRENT = (
    f"{FOR('f')} AND NOT EXISTS (SELECT FROM gst_files n WHERE n.month = f.month AND NOT n.adds AND n.seq > f.seq AND {FOR('n')})"
)


def whose(own: dict | None) -> dict:
    return {"own": own and own["gstin"], "main": own and own["main"], "stores": own and own["stores"]}


def plain(number: str) -> str:
    """People leave out dashes, slashes and leading zeros when they type a bill's number."""
    parts = re.findall(r"[A-Z]+|[0-9]+", number.upper())
    return "/".join(part.lstrip("0") or "0" if part.isdigit() else part for part in parts)


def year_of(day: date) -> str:
    return financial_year(datetime.combine(day, time(12), IST))


def key_of(row: dict, number: str | None = None) -> str:
    return f"{row['gstin']}:{row['kind']}:{year_of(row['day'])}:{plain(number or row['number'])}"


def portal_rows(caller: Caller, own: dict | None) -> list[dict]:
    """The rows of every month, without those that were amended later."""
    rows = caller.db.execute(
        "SELECT f.month, r.* FROM gst_file_rows r JOIN gst_files f ON f.id = r.file_id "
        f"WHERE {CURRENT} ORDER BY f.month, r.supplier, r.day, r.number", whose(own)
    ).fetchall()
    amended, unique = {}, {}
    for row in rows:
        row["key"] = key_of(row)
        unique[row["month"], row["key"]] = row  # The same part may have been added twice.
    rows = list(unique.values())
    for row in rows:
        if row["replaces"]:
            amended[key_of(row, row["replaces"])] = amended[row["key"]] = row["month"]
    return [row for row in rows if row["replaces"] or amended.get(row["key"], date.min) < row["month"]]


def without_year(gstin: str, number: str, day: date) -> str:
    """The same bill number without the financial year, however it is written."""
    year = year_of(day)
    start, end = year[:2], year[2:]
    text = f"/{plain(number)}/"
    for spelling in (f"20{start}/20{end}", f"20{start}/{end}", f"{start}/{end}", f"20{start}{end}", year):
        if (shorter := text.replace(f"/{spelling}/", "/", 1)) != text and re.search(r"[0-9]", shorter):
            text = shorter
            break
    return f"{gstin}:{year}:{text}"


def same_tax(row: dict, ours: dict) -> bool:
    return all(abs(row[part] - ours[part]) <= CLOSE for part in ("taxable", *TAXES))


def match(rows: list[dict], documents: list[dict], choices: dict[str, dict]) -> None:
    """Give each row its state and the shop's own document, if there is one.

    First what a person matched, then the same number, then the same amounts at about the
    same time. Every document of the shop belongs to one row at most.
    """
    free = {one["id"]: one for one in documents}

    def join(row: dict, ours: dict, by: str) -> None:
        row["ours"], row["matched_by"] = free.pop(ours["id"]), by

    for row in rows:
        row["ours"] = row["matched_by"] = None
        row["choice"] = choices.get(row["key"], {"choice": "open", "note": "", "document_id": None})
    for row in rows:
        if chosen := free.get(row["choice"]["document_id"]):
            join(row, chosen, "person")
    # The number on the shop's own notes is not the supplier's, so only bills have a number to match.
    numbered: dict[str, list[dict]] = {}
    for one in free.values():
        if one["kind"] in OURS["bill"]:
            key = key_of({"gstin": one["party_gstin"], "kind": "bill", "day": one["day"], "number": one["supplier_ref"]})
            numbered.setdefault(key, []).append(one)
    for row in rows:
        if not row["ours"]:
            for one in numbered.get(row["key"], []):
                if one["id"] in free:
                    join(row, one, "number")
                    break
    # The year inside a number, such as INV/26-27/123, that one of the two left out.
    short: dict[str, list[dict]] = {}
    for one in free.values():
        if one["kind"] in OURS["bill"]:
            short.setdefault(without_year(one["party_gstin"], one["supplier_ref"], one["day"]), []).append(one)
    for row in rows:
        if not row["ours"] and row["kind"] == "bill":
            same = [one for one in short.get(without_year(row["gstin"], row["number"], row["day"]), []) if one["id"] in free]
            if len(same) == 1:
                join(row, same[0], "number")
    by_supplier: dict[str, list[dict]] = {}
    for one in free.values():
        by_supplier.setdefault(one["party_gstin"], []).append(one)
    for row in rows:
        if row["ours"]:
            continue
        near = [
            one for one in by_supplier.get(row["gstin"], [])
            if one["id"] in free and one["kind"] in OURS[row["kind"]] and same_tax(row, one)
            and abs(one["day"] - row["day"]) <= NEAR
        ]
        if len(near) == 1:  # With two alike, a person has to choose.
            join(row, near[0], "amount")
    # The supplier reported it under their GSTIN of another state. The PAN inside it is the same.
    by_pan: dict[tuple, list[dict]] = {}
    for one in free.values():
        if one["kind"] in OURS["bill"]:
            by_pan.setdefault((one["party_gstin"][2:12], year_of(one["day"]), plain(one["supplier_ref"])), []).append(one)
    for row in rows:
        if not row["ours"] and row["kind"] == "bill":
            same = [one for one in by_pan.get((row["gstin"][2:12], year_of(row["day"]), plain(row["number"])), []) if one["id"] in free]
            if len(same) == 1:
                join(row, same[0], "pan")
    for row in rows:
        if not row["ours"]:
            row["state"] = "not_entered"
        elif row["ours"]["party_gstin"] != row["gstin"] and row["matched_by"] == "pan":
            row["state"] = "other_gstin"
        elif not same_tax(row, row["ours"]):
            row["state"] = "differs"
        elif row["matched_by"] == "amount" and row["kind"] == "bill":
            row["state"] = "likely"
        else:
            row["state"] = "matched"


def our_documents(caller: Caller, own: dict | None) -> list[dict]:
    with every_store(caller):
        return caller.db.execute(
            "SELECT d.id, d.kind, d.number, d.party_name, (SELECT p.phone FROM parties p WHERE p.id = d.party_id) AS phone, d.party_gstin, d.supplier_ref, d.taxable, "
            "  d.cgst, d.sgst, d.igst, d.total, CASE WHEN d.kind = 'purchase' THEN d.supplier_date "
            "    ELSE (d.at AT TIME ZONE 'Asia/Kolkata')::date END AS day, "
            # A bill that was sent back in full was a mistake, or its tax is gone.
            "  d.kind = 'purchase' AND coalesce((SELECT sum(r.taxable) FROM documents r "
            "    WHERE r.original_id = d.id AND r.kind = 'purchase_return'), 0) >= d.taxable AS undone "
            "FROM documents d WHERE d.kind LIKE 'purchase%%' AND d.party_gstin IS NOT NULL AND (%(own)s::text IS NULL OR d.store_id = ANY(%(stores)s::uuid[])) "
            "  AND d.cgst + d.sgst + d.igst > 0 UNION ALL "
            # Rent, courier and phone bills are entered as expenses.
            "SELECT m.id, 'expense', m.category, t.supplier, '', t.gstin, t.bill_number, t.taxable, t.cgst, t.sgst, t.igst, "
            "  t.taxable + t.cgst + t.sgst + t.igst, t.bill_day, false "
            "FROM expense_taxes t JOIN money_entries m ON m.id = t.entry_id "
            f"WHERE t.gstin IS NOT NULL AND {NOT_CANCELLED} AND (%(own)s::text IS NULL OR m.store_id = ANY(%(stores)s::uuid[])) UNION ALL "
            # Goods from a store with another GSTIN. The credit counts once they have arrived.
            "SELECT t.id, 'transfer', t.number, f.name, '', t.gstin, t.number, w.taxable, w.cgst, w.sgst, w.igst, "
            "  w.taxable + w.cgst + w.sgst + w.igst, (t.at AT TIME ZONE 'Asia/Kolkata')::date, false "
            "FROM transfers t JOIN stores f ON f.id = t.from_store JOIN transfer_receipts r ON r.transfer_id = t.id AND NOT r.cancelled "
            "CROSS JOIN LATERAL (SELECT sum(taxable)::bigint AS taxable, sum(cgst)::bigint AS cgst, sum(sgst)::bigint AS sgst, "
            "  sum(igst)::bigint AS igst FROM transfer_lines l WHERE l.transfer_id = t.id) w "
            "WHERE t.to_gstin = %(own)s AND w.cgst + w.sgst + w.igst > 0 ORDER BY day, number", whose(own)
        ).fetchall()


def compare(caller: Caller, own: dict | None) -> tuple[list[dict], list[dict]]:
    """Every row of the portal with its match, and the shop's documents that no row matches."""
    rows, documents = portal_rows(caller, own), our_documents(caller, own)
    choices = {
        row["key"]: row for row in caller.db.execute(
            "SELECT DISTINCT ON (c.key) c.key, c.choice, c.note, c.document_id, u.name AS by, c.at "
            "FROM gst_choices c JOIN users u ON u.id = c.user_id ORDER BY c.key, c.seq DESC"
        )
    }
    match(rows, documents, choices)
    used = {row["ours"]["id"] for row in rows if row["ours"]}
    return rows, [one for one in documents if one["id"] not in used]


def tax_of(row: dict) -> int:
    return (-1 if row["kind"] == "credit" else 1) * sum(row[tax] for tax in TAXES)


@router.get("/api/gst-match")
def gst_match(caller: See, month: date | None = None, gstin: str | None = None):
    """One month of the portal's list, next to the shop's own bills. The newest month
    unless another is chosen."""
    own = chosen(caller, gstin)
    files = caller.db.execute(
        "SELECT f.month, f.made_on, f.at, u.name AS by FROM gst_files f JOIN users u ON u.id = f.user_id "
        f"WHERE {CURRENT} ORDER BY f.month DESC, f.seq", whose(own)
    ).fetchall()
    months = list(dict.fromkeys(row["month"] for row in files))
    month = month.replace(day=1) if month else months[0] if months else None
    rows, missing = compare(caller, own)
    shown = [row for row in rows if row["month"] == month]
    sums = {"claim": 0, "check": 0, "wait": 0, "cannot": 0}
    for row in shown:
        choice = row["choice"]["choice"]
        if not row["claimable"] or row["reverse"]:
            row["place"] = "cannot"
        elif choice in ("wait", "reject"):
            row["place"] = "wait"
        elif choice == "accept" or row["state"] == "matched":
            row["place"] = "claim"
        else:
            row["place"] = "check"
        sums[row["place"]] += tax_of(row)
        for name in ("business_id", "file_id", "row"):
            del row[name]
    late = []
    if month and months:
        end = (month + timedelta(days=32)).replace(day=1)
        # Bills from before the first file may have been on a list that was never uploaded.
        late = [
            one for one in missing
            if one["kind"] in OURS["bill"] and not one["undone"] and months[-1] <= one["day"] < end
        ]
    return {
        "gstins": registrations(caller), "gstin": own and own["gstin"],
        "months": months, "month": month, "rows": shown, "sums": sums, "missing": late,
        # The last day to claim the GST of a financial year is 30 November after it.
        "last_chance": last_chance(missing),
        "missing_tax": sum(sum(one[tax] for tax in TAXES) for one in late),
        "files": [row for row in files if row["month"] == month],
        # For matching by hand.
        "unmatched": [one for one in missing if month and not one["undone"] and one["kind"] not in ("expense", "transfer")],
    }


def last_chance(missing: list[dict]) -> dict | None:
    """Bills of the financial year before this one whose GST is lost after 30 November."""
    day = today()
    if not 4 <= day.month <= 11:
        return None
    first = date(day.year - 1, 4, 1)
    late = [one for one in missing if one["kind"] in OURS["bill"] and not one["undone"] and first <= one["day"] < date(day.year, 4, 1)]
    return {"bills": len(late), "tax": sum(sum(one[tax] for tax in TAXES) for one in late), "until": date(day.year, 11, 30)} if late else None


class Choice(BaseModel):
    key: Annotated[str, Field(max_length=120)]
    choice: Literal["open", "accept", "wait", "reject"]
    document_id: UUID | None = None
    note: Note = ""


@router.post("/api/gst-match/choices", status_code=204)
def choose(body: Annotated[list[Choice], Field(min_length=1, max_length=2000)], caller: Edit, gstin: str | None = None):
    rows, missing = compare(caller, chosen(caller, gstin))
    known = {row["key"]: row for row in rows}
    free = {one["id"]: one for one in missing}
    for one in body:
        row = known.get(one.key)
        if not row:
            raise HTTPException(404, "This document is no longer on the portal's list. Reload the page.")
        already = row["ours"] and row["ours"]["id"] == one.document_id
        if one.document_id and not already:
            ours = free.get(one.document_id)
            if not ours or ours["party_gstin"][2:12] != row["gstin"][2:12] or ours["kind"] not in OURS[row["kind"]]:
                raise HTTPException(422, "Choose a bill of the same supplier that has no match yet")
            del free[one.document_id]
        if row["ours"] and row["ours"]["kind"] in ("expense", "transfer"):
            one.document_id = None  # It is found again by its number or its amount.
    with caller.db.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO gst_choices (business_id, key, choice, document_id, note, user_id) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            [(caller.business_id, one.key, one.choice, one.document_id, one.note, caller.user_id) for one in body],
        )
