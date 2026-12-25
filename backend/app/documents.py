"""Saving bills, purchases and returns. All four are documents with lines, and each
one moves stock."""

from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from fastapi import HTTPException

from app import recipes, serials, stock
from app.core import Caller, every_store, financial_year, lock
from app.fields import MAX_AMOUNT
from app.taxes import Tax, divide, round_off

STOCK = {"sale": -1, "sale_return": 1, "purchase": 1, "purchase_return": -1}
# Every other kind takes away from what was sold or bought.
ADDS = "('sale', 'purchase', 'sale_debit', 'purchase_debit')"
SALE_KINDS = "('sale', 'sale_return', 'sale_credit', 'sale_debit')"
PURCHASE_KINDS = "('purchase', 'purchase_return', 'purchase_credit', 'purchase_debit')"
# What returns and notes have taken off document d.
TAKEN_OFF = (
    f"coalesce((SELECT sum(CASE WHEN r.kind IN {ADDS} THEN -r.total ELSE r.total END) "
    "FROM documents r WHERE r.original_id = d.id), 0)::bigint"
)
BELOW_COST = "Sold below cost"
LATE = "After the GST cut-off, so it does not lower GST"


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
    batch: UUID | None = None
    serials: list[str] = field(default_factory=list)
    free: int = 0  # given on top of qty, at no price
    schedule: str = ""  # of a medicine, for the prescription register
    valued: bool = False  # the average cost has these goods already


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


def next_number(caller: Caller, prefix: str, at: datetime, store: UUID | None = None) -> str:
    """With a store it is a paper for the GST returns, and each state's GSTIN has a series of its own.
    shortcut: two GSTINs in one state share a series, until a shop needs that."""
    if store:
        prefix += caller.db.execute(
            "SELECT CASE WHEN t.gstin <> b.gstin AND t.state_code <> b.state_code THEN t.state_code ELSE '' END AS more "
            "FROM store_tax t JOIN businesses b ON b.id = t.business_id WHERE t.id = %s", (store,)).fetchone()["more"] or ""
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
            "%s, %s, %s, %s, %s, %s, %s, %s)",
            [
                (caller.business_id, document["id"], one.line, one.item_id, one.name, one.hsn,
                 one.unit, one.gst_bp, one.qty, one.price, one.discount, *one.tax,
                 one.tax.total, one.cost, one.free, one.schedule)
                for one in lines
            ],
        )
        if document["kind"] not in STOCK:  # A note about the value only.
            return {key: document[key] for key in ("id", "number", "total")}
    kits = recipes.parts_sold(caller, lines, document.get("original_id")) if document["kind"].startswith("sale") else {}
    stock.enter(
        caller, document["store_id"], document["kind"],
        [
            stock.Move(
                one.item_id, STOCK[document["kind"]] * (one.qty + one.free), one.batch, line=one.line,
                cost=None if document["kind"] == "sale" or one.valued else one.cost,
            )
            for one in lines if one.line not in kits
        ] + [
            stock.Move(item_id, STOCK[document["kind"]] * qty, line=line)
            for line, parts in kits.items() for item_id, qty in parts
        ],
        document.get("original_id"),
        document_id=document["id"], user_id=document["user_id"], at=document["at"],
    )
    return {"id": document["id"], "number": document["number"], "total": document["total"]}


def load(caller: Caller, document_id: UUID, *kinds: str) -> dict:
    """One document with its lines, payments, and how much of each line came back."""
    document = caller.db.execute(
        "SELECT d.*, u.name AS made_by, o.number AS original_number, "
        "       q.name AS salesperson, w.number AS order_number, y.address AS delivery_address, "
        "       s.name AS store, coalesce(s.gstin, b.gstin) AS own_gstin, s.address AS store_address, coalesce(p.phone, '') AS party_phone, "
        "       s.drug_licence, s.pharmacist, s.fssai, coalesce(p.address, '') AS party_address, "
        "       coalesce(p.drug_licence, '') AS party_licence "
        "FROM documents d JOIN users u ON u.id = d.user_id JOIN stores s ON s.id = d.store_id "
        "JOIN businesses b ON b.id = d.business_id LEFT JOIN documents o ON o.id = d.original_id "
        "LEFT JOIN salespeople q ON q.id = d.salesperson_id "
        "LEFT JOIN sale_orders w ON w.id = d.sale_order_id "
        "LEFT JOIN deliveries y ON y.document_id = d.id LEFT JOIN parties p ON p.id = d.party_id "
        "WHERE d.id = %s AND d.kind = ANY(%s)", (document_id, list(kinds)),
    ).fetchone()
    if not document:
        raise HTTPException(404, "Not found")
    del document["request_hash"], document["business_id"]
    if not caller.can("items.cost.view"):
        document["flags"] = [flag for flag in document["flags"] if flag != BELOW_COST]
    document["lines"] = caller.db.execute(
        "SELECT l.line, l.item_id, l.name, l.hsn, l.unit, l.gst_bp, l.qty, l.price, l.discount, "
        "  l.taxable, l.cgst, l.sgst, l.igst, l.total, l.cost, l.free, l.schedule, i.pack, i.case_size, "
        "  i.brand, coalesce(("
        "    SELECT sum(r.qty) FROM document_lines r JOIN documents d ON d.id = r.document_id "
        "    WHERE d.original_id = l.document_id AND r.line = l.line), 0)::bigint AS returned, "
        "  CASE WHEN o.kind = 'sale' AND i.warranty_months > 0 THEN "
        "    ((o.at AT TIME ZONE 'Asia/Kolkata') + make_interval(months => i.warranty_months))::date "
        "  END AS warranty "
        "FROM document_lines l JOIN documents o ON o.id = l.document_id "
        "JOIN items i ON i.id = l.item_id WHERE l.document_id = %s ORDER BY l.line", (document_id,),
    ).fetchall()
    numbers = serials.on_document(caller, document_id)
    batches = caller.db.execute(
        "SELECT m.item_id, m.line, b.number, b.expires, b.mrp, abs(sum(m.qty))::bigint AS qty "
        "FROM stock_moves m JOIN batches b ON b.id = m.batch_id WHERE m.document_id = %s "
        "GROUP BY m.item_id, m.line, b.id ORDER BY b.number", (document_id,),
    ).fetchall()
    for line in document["lines"]:
        line["serials"] = numbers.get(line["line"], [])
        # Movements from before lines were kept belong to every line of the item.
        line["batches"] = [
            {key: one[key] for key in ("number", "expires", "mrp", "qty")} for one in batches
            if one["item_id"] == line["item_id"] and one["line"] in (None, line["line"])
        ]
        line["batch"] = ", ".join(one["number"] for one in line["batches"])
        if not caller.can("items.cost.view"):
            del line["cost"]
    document["payments"] = caller.db.execute(
        "SELECT method, abs(amount) AS amount, NULL AS code FROM money_entries "
        "WHERE document_id = %(id)s UNION ALL "
        "SELECT 'credit', abs(e.amount), v.code FROM voucher_entries e "
        "JOIN vouchers v ON v.id = e.voucher_id WHERE e.document_id = %(id)s UNION ALL "
        "SELECT 'points', abs(amount), NULL FROM point_entries "
        "WHERE document_id = %(id)s AND kind = 'used'", {"id": document_id},
    ).fetchall()
    document["codes"] = caller.db.execute(
        "SELECT * FROM (SELECT DISTINCT ON (kind) kind, number, ack, day, qr FROM document_codes "
        "  WHERE document_id = %s ORDER BY kind, seq DESC) c WHERE number <> ''", (document_id,),
    ).fetchall()
    document["offers"] = caller.db.execute(
        "SELECT o.name, u.amount FROM document_offers u JOIN offers o ON o.id = u.offer_id "
        "WHERE u.document_id = %s ORDER BY u.amount DESC", (document_id,),
    ).fetchall()
    document["points"] = caller.db.execute(
        "SELECT coalesce(sum(points) FILTER (WHERE kind = 'earned'), 0)::bigint AS n "
        "FROM point_entries WHERE document_id = %s", (document_id,),
    ).fetchone()["n"]
    document["rx"] = caller.db.execute(
        "SELECT patient, patient_address, phone, doctor, doctor_reg, doctor_address, day, refill_on, refill_ok, guardian "
        "FROM prescriptions WHERE document_id = %s", (document_id,),
    ).fetchone()
    document["changes"] = caller.db.execute(
        "SELECT id, kind, number, at, total FROM documents WHERE original_id = %s ORDER BY at",
        (document_id,),
    ).fetchall()
    return document


def lines_left(caller: Caller, original_id: UUID) -> list[dict]:
    """Each line of a bill as it stands after its credit and debit notes, with what has
    come back already in the r_ columns."""
    parts = ("discount", "taxable", "cgst", "sgst", "igst")
    returned = ", ".join(
        f"coalesce(sum(x.{part}) FILTER (WHERE d.kind IN ('sale_return', 'purchase_return')), 0)"
        f"::bigint AS r_{part}" for part in ("qty", "free", *parts)
    )
    changed = ", ".join(
        f"(l.{part} + coalesce(sum(CASE WHEN d.kind IN ('sale_debit', 'purchase_debit') THEN x.{part} "
        f"WHEN d.kind IN ('sale_credit', 'purchase_credit') THEN -x.{part} END), 0))::bigint "
        f"AS {part}" for part in parts
    )
    return caller.db.execute(
        "SELECT l.line, l.item_id, l.name, l.hsn, l.unit, l.gst_bp, l.qty, l.price, l.cost, "
        f"      l.free, l.schedule, {changed}, {returned} "
        "FROM document_lines l LEFT JOIN documents d ON d.original_id = l.document_id "
        "LEFT JOIN document_lines x ON x.document_id = d.id AND x.line = l.line "
        "WHERE l.document_id = %s GROUP BY l.document_id, l.line ORDER BY l.line", (original_id,),
    ).fetchall()


def lines_to_return(
    caller: Caller, original: dict, wanted: dict[int, int]
) -> tuple[list[Line], int]:
    """The lines of a return, and its rounding.

    Each amount is the returned share of the original. The last piece to come back
    takes whatever is left, so returning everything always adds up to the bill. Free
    pieces come back in proportion, because they were only free with the rest.
    """
    rows = lines_left(caller, original["id"])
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
        free = row["free"] - row["r_free"]
        if qty < left:  # Whole pieces only.
            free = min(row["free"] * qty // row["qty"] // 1000 * 1000, free)
        lines.append(Line(
            row["line"], row["item_id"], row["name"], row["hsn"], row["unit"], row["gst_bp"],
            qty, row["price"], share("discount"),
            Tax(share("taxable"), cgst, cgst, share("igst")), row["cost"], free=free,
            schedule=row["schedule"],
        ))
    total = sum(line.tax.total for line in lines)
    if everything:
        earlier = caller.db.execute(
            f"SELECT {TAKEN_OFF} AS n FROM documents d WHERE d.id = %s", (original["id"],)
        ).fetchone()["n"]
        return lines, max(original["total"] - earlier - total, -total)
    return lines, round_off(total) if original["round_off"] or total % 100 else 0
