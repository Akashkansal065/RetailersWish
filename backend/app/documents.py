"""Saving bills, purchases and returns. All four are documents with lines, and each
one moves stock."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from fastapi import HTTPException

from app.core import Caller, every_store, financial_year, lock
from app.fields import MAX_AMOUNT
from app.taxes import Tax, divide, round_off

STOCK = {"sale": -1, "sale_return": 1, "purchase": 1, "purchase_return": -1}


@dataclass
class Line:
    line: int
    item_id: UUID
    name: str
    hsn: str
    unit: str
    gst_bp: int
    qty: int
    price: int
    discount: int
    tax: Tax
    cost: int | None


def saved_before(caller: Caller, document_id: UUID, request_hash: bytes) -> dict | None:
    """Find the document when this request is a repeat, such as a second click.

    Two copies arriving together wait for each other here.
    """
    lock(caller, document_id)
    with every_store(caller):
        row = caller.db.execute(
            "SELECT id, number, total, request_hash FROM documents WHERE id = %s", (document_id,)
        ).fetchone()
    if row and row.pop("request_hash") != request_hash:
        raise HTTPException(409, "Something different was already saved with this ID")
    return row


def next_number(caller: Caller, prefix: str, at: datetime) -> str:
    year = financial_year(at)
    last = caller.db.execute(
        "INSERT INTO number_series (business_id, prefix, year, last) VALUES (%s, %s, %s, 1) "
        "ON CONFLICT (business_id, prefix, year) DO UPDATE SET last = number_series.last + 1 "
        "RETURNING last", (caller.business_id, prefix, year),
    ).fetchone()["last"]
    return f"{prefix}/{year}/{last:06d}"


def save(caller: Caller, document: dict, lines: list[Line]) -> dict:
    """Write the document, its lines and its stock movements. Tax totals are added up here."""
    document = {
        "business_id": caller.business_id,
        "user_id": caller.user_id,
        **document,
        "discount": sum(line.discount for line in lines),
        **{
            part: sum(getattr(line.tax, part) for line in lines)
            for part in ("taxable", "cgst", "sgst", "igst")
        },
    }
    document["total"] = sum(line.tax.total for line in lines) + document["round_off"]
    if document["total"] > MAX_AMOUNT:
        raise HTTPException(422, "The total is too large")
    columns = ", ".join(document)
    caller.db.execute(
        f"INSERT INTO documents ({columns}) VALUES ({', '.join(['%s'] * len(document))})",
        list(document.values()),
    )
    with caller.db.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO document_lines VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
            "%s, %s, %s, %s, %s, %s)",
            [
                (caller.business_id, document["id"], one.line, one.item_id, one.name, one.hsn,
                 one.unit, one.gst_bp, one.qty, one.price, one.discount, *one.tax,
                 one.tax.total, one.cost)
                for one in lines
            ],
        )
        cursor.executemany(
            "INSERT INTO stock_moves "
            "(business_id, store_id, item_id, qty, kind, document_id, user_id, at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            [
                (caller.business_id, document["store_id"], one.item_id,
                 STOCK[document["kind"]] * one.qty, document["kind"], document["id"],
                 document["user_id"], document["at"])
                for one in lines
            ],
        )
    return {"id": document["id"], "number": document["number"], "total": document["total"]}


def load(caller: Caller, document_id: UUID, kind: str) -> dict:
    """One document with its lines, payments, and how much of each line came back."""
    document = caller.db.execute(
        "SELECT d.*, u.name AS made_by, o.number AS original_number, "
        "       s.name AS store, s.address AS store_address "
        "FROM documents d JOIN users u ON u.id = d.user_id JOIN stores s ON s.id = d.store_id "
        "LEFT JOIN documents o ON o.id = d.original_id "
        "WHERE d.id = %s AND d.kind = %s", (document_id, kind),
    ).fetchone()
    if not document:
        raise HTTPException(404, "Not found")
    del document["request_hash"], document["business_id"]
    document["lines"] = caller.db.execute(
        "SELECT l.line, l.item_id, l.name, l.hsn, l.unit, l.gst_bp, l.qty, l.price, l.discount, "
        "  l.taxable, l.cgst, l.sgst, l.igst, l.total, l.cost, coalesce(("
        "    SELECT sum(r.qty) FROM document_lines r JOIN documents d ON d.id = r.document_id "
        "    WHERE d.original_id = l.document_id AND r.line = l.line), 0)::bigint AS returned "
        "FROM document_lines l WHERE l.document_id = %s ORDER BY l.line", (document_id,),
    ).fetchall()
    if not caller.can("items.cost.view"):
        for line in document["lines"]:
            del line["cost"]
    document["payments"] = caller.db.execute(
        "SELECT method, abs(amount) AS amount FROM money_entries WHERE document_id = %s "
        "ORDER BY seq", (document_id,),
    ).fetchall()
    return document


def lines_to_return(
    caller: Caller, original: dict, wanted: dict[int, int]
) -> tuple[list[Line], int]:
    """The lines of a return, and its rounding.

    Each amount is the returned share of the original. The last piece to come back
    takes whatever is left, so returning everything always adds up to the bill.
    """
    rows = caller.db.execute(
        "SELECT l.*, coalesce(r.qty, 0)::bigint AS r_qty, coalesce(r.discount, 0)::bigint AS r_discount, "
        "  coalesce(r.taxable, 0)::bigint AS r_taxable, coalesce(r.cgst, 0)::bigint AS r_cgst, "
        "  coalesce(r.igst, 0)::bigint AS r_igst "
        "FROM document_lines l LEFT JOIN ("
        "  SELECT line, sum(qty) AS qty, sum(x.discount) AS discount, sum(x.taxable) AS taxable, "
        "         sum(x.cgst) AS cgst, sum(x.igst) AS igst "
        "  FROM document_lines x JOIN documents d ON d.id = x.document_id "
        "  WHERE d.original_id = %(id)s GROUP BY line"
        ") r ON r.line = l.line WHERE l.document_id = %(id)s ORDER BY l.line",
        {"id": original["id"]},
    ).fetchall()
    if not set(wanted) <= {row["line"] for row in rows}:
        raise HTTPException(422, "That line is not on the bill")
    lines, everything = [], True
    for row in rows:
        qty, left = wanted.get(row["line"], 0), row["qty"] - row["r_qty"]
        if qty > left:
            raise HTTPException(409, f"Only {left / 1000:g} of {row['name']} can still be returned")
        everything = everything and qty == left
        if not qty:
            continue

        def share(part, row=row, qty=qty, left=left):
            if qty == left:
                return row[part] - row[f"r_{part}"]
            return min(divide(row[part] * qty, row["qty"]), row[part] - row[f"r_{part}"])

        cgst = share("cgst")
        lines.append(Line(
            row["line"], row["item_id"], row["name"], row["hsn"], row["unit"], row["gst_bp"],
            qty, row["price"], share("discount"),
            Tax(share("taxable"), cgst, cgst, share("igst")), row["cost"],
        ))
    total = sum(line.tax.total for line in lines)
    if everything:
        earlier = caller.db.execute(
            "SELECT coalesce(sum(total), 0)::bigint AS n FROM documents WHERE original_id = %s",
            (original["id"],),
        ).fetchone()["n"]
        return lines, max(original["total"] - earlier - total, -total)
    return lines, round_off(total) if original["round_off"] or total % 100 else 0
