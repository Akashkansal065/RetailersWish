"""Files for the government's e-invoice and e-way bill portals, and the numbers they give back.

Both portals take a file by hand without any account with us. E-invoices are for bills and
notes to GST-registered buyers, once the business is large enough to need them.
"""

import re
from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StringConstraints

from app import gstn
from app.core import IST, Caller, between, lock, needs
from app.gstr1 import percent, rupees, unit_code

router = APIRouter()

See = Annotated[Caller, needs("billing.einvoices.view")]
SeeTrips = Annotated[Caller, needs("billing.ewaybills.view")]
EditTrips = Annotated[Caller, needs("billing.ewaybills.edit")]

TYPES = {"sale": "INV", "transfer": "INV", "sale_return": "CRN", "sale_credit": "CRN", "sale_debit": "DBN"}
CODE = (
    "LEFT JOIN LATERAL (SELECT number, ack, day, qr FROM document_codes c WHERE c.document_id = d.id "
    "  AND c.kind = '{kind}' ORDER BY c.seq DESC LIMIT 1) {name} ON true "
)
DOCUMENTS = (
    "SELECT d.id, d.kind, d.number, d.at, d.party_name, d.party_gstin, d.place, d.taxable, d.cgst, d.sgst, "
    "  d.igst, d.round_off, d.total, o.number AS original_number, o.at AS original_at, "
    "  b.name AS seller, coalesce(s.gstin, b.gstin) AS gstin, CASE WHEN s.gstin IS NULL THEN b.state_code ELSE left(s.gstin, 2) END AS state_code, "
    "  s.address AS from_address, s.city AS from_city, s.pincode AS from_pincode, coalesce(p.address, '') AS address, coalesce(p.city, '') AS city, "
    "  coalesce(p.pincode, '') AS pincode, coalesce(p.phone, '') AS phone, y.address AS delivery_address, "
    "  coalesce(nullif(i.number, ''), '') AS irn, coalesce(nullif(w.number, ''), '') AS eway "
    "FROM documents d JOIN businesses b ON b.id = d.business_id JOIN stores s ON s.id = d.store_id "
    "LEFT JOIN documents o ON o.id = d.original_id LEFT JOIN parties p ON p.id = d.party_id "
    "LEFT JOIN deliveries y ON y.document_id = d.id "
    + CODE.format(kind="einvoice", name="i") + CODE.format(kind="eway", name="w")
)
# Goods for a store of the business that has another GSTIN, which the law treats as a customer.
TRANSFERS = (
    "SELECT t.id, 'transfer' AS kind, t.number, t.at, b.name || ', ' || o.name AS party_name, t.to_gstin AS party_gstin, "
    "  left(t.to_gstin, 2) AS place, l.taxable, l.cgst, l.sgst, l.igst, 0 AS round_off, l.taxable + l.cgst + l.sgst + l.igst AS total, "
    "  NULL AS original_number, NULL AS original_at, b.name AS seller, t.gstin, left(t.gstin, 2) AS state_code, "
    "  s.address AS from_address, s.city AS from_city, s.pincode AS from_pincode, o.address, o.city, o.pincode, '' AS phone, "
    "  coalesce((SELECT number FROM document_codes c WHERE c.transfer_id = t.id AND c.kind = 'einvoice' ORDER BY c.seq DESC LIMIT 1), '') AS irn "
    "FROM transfers t JOIN businesses b ON b.id = t.business_id JOIN stores s ON s.id = t.from_store JOIN stores o ON o.id = t.to_store "
    "CROSS JOIN LATERAL (SELECT sum(taxable)::bigint AS taxable, sum(cgst)::bigint AS cgst, sum(sgst)::bigint AS sgst, "
    "  sum(igst)::bigint AS igst FROM transfer_lines x WHERE x.transfer_id = t.id) l "
    "WHERE t.gstin IS NOT NULL AND l.cgst + l.igst > 0 AND NOT EXISTS (SELECT FROM transfer_receipts r WHERE r.transfer_id = t.id AND r.cancelled) "
)
# Notes that change a value have no quantity.
TRANSFER_LINES = (
    "SELECT l.transfer_id AS document_id, l.line, l.name, l.hsn, l.unit, l.gst_bp, l.qty, l.taxable, l.cgst, l.sgst, l.igst, "
    "  l.taxable + l.cgst + l.sgst + l.igst AS total, 0 AS free FROM transfer_lines l WHERE l.transfer_id = ANY(%s) ORDER BY 1, l.line"
)
LINES = (
    "SELECT l.document_id, l.line, l.name, l.hsn, l.unit, l.gst_bp, l.qty, l.taxable, l.cgst, l.sgst, "
    "  l.igst, l.total, l.free FROM document_lines l WHERE l.document_id = ANY(%s) ORDER BY l.document_id, l.line"
)


def day(at) -> str:
    return f"{at.astimezone(IST):%d/%m/%Y}"


def tidy(text: str, most: int) -> str:
    """The portals refuse line breaks and some marks."""
    return " ".join(re.sub(r"[\"\\\r\n\t]", " ", text).split())[:most]


def with_lines(caller: Caller, documents: list[dict], query: str = LINES) -> list[dict]:
    lines: dict[UUID, list] = {}
    for row in caller.db.execute(query, ([one["id"] for one in documents],)):
        lines.setdefault(row["document_id"], []).append(row)
    return [one | {"lines": lines[one["id"]]} for one in documents]


def missing(document: dict) -> list[str]:
    """What the portal would refuse this document for."""
    found = []
    for who, prefix in (("the store", "from_"), ("the customer", "")):
        gaps = [
            name for name, ok in (
                ("address", document[f"{prefix}address"].strip()),
                ("town", len(document[f"{prefix}city"].strip()) >= 3),
                ("PIN code", re.fullmatch(r"[1-9]\d{5}", document[f"{prefix}pincode"])),
            ) if not ok
        ]
        if gaps:
            found.append(f"{' and '.join(gaps)} of {who}")
    if any(not 4 <= len(line["hsn"]) <= 8 for line in document["lines"]):
        found.append("HSN code of an item")
    return found


def invoice(one: dict) -> dict:
    state = one["state_code"] or one["gstin"][:2]
    money = {"CgstVal": one["cgst"], "SgstVal": one["sgst"], "IgstVal": one["igst"]}
    body = {
        "Version": "1.1",
        "TranDtls": {"TaxSch": "GST", "SupTyp": "B2B", "RegRev": "N", "IgstOnIntra": "N"},
        "DocDtls": {"Typ": TYPES[one["kind"]], "No": one["number"], "Dt": day(one["at"])},
        "SellerDtls": {
            "Gstin": one["gstin"], "LglNm": tidy(one["seller"], 100), "Addr1": tidy(one["from_address"], 100),
            "Loc": tidy(one["from_city"], 50), "Pin": int(one["from_pincode"]), "Stcd": state,
        },
        "BuyerDtls": {
            "Gstin": one["party_gstin"], "LglNm": tidy(one["party_name"], 100), "Pos": one["place"] or state,
            "Addr1": tidy(one["address"], 100), "Loc": tidy(one["city"], 100), "Pin": int(one["pincode"]),
            "Stcd": one["party_gstin"][:2],
        },
        "ItemList": [goods(place, line) for place, line in enumerate(one["lines"], start=1)],
        "ValDtls": {
            "AssVal": rupees(one["taxable"]), **{name: rupees(amount) for name, amount in money.items()},
            "RndOffAmt": rupees(one["round_off"]), "TotInvVal": rupees(one["total"]),
        },
    }
    if one["original_number"]:
        body["RefDtls"] = {"PrecDocDtls": [
            {"InvNo": one["original_number"], "InvDt": day(one["original_at"])},
        ]}
    return body


def goods(place: int, line: dict) -> dict:
    qty = line["qty"] or 1000  # A note about the value only still needs a quantity.
    return {
        "SlNo": str(place), "PrdDesc": tidy(line["name"], 300), "IsServc": "Y" if line["hsn"].startswith("99") else "N",
        "HsnCd": line["hsn"], "Qty": qty / 1000, "FreeQty": line["free"] / 1000, "Unit": unit_code(line["unit"]),
        "UnitPrice": round(line["taxable"] * 10 / qty, 3), "TotAmt": rupees(line["taxable"]), "Discount": 0,
        "AssAmt": rupees(line["taxable"]), "GstRt": percent(line), "IgstAmt": rupees(line["igst"]),
        "CgstAmt": rupees(line["cgst"]), "SgstAmt": rupees(line["sgst"]), "TotItemVal": rupees(line["total"]),
    }


EWAY_FROM = 50_000_00  # rule 138 of the CGST Rules


@router.get("/api/einvoices")
def einvoices(start: date, end: date, caller: See):
    """Bills and notes to registered buyers, what each still misses, and one file for the rest."""
    documents = with_lines(caller, caller.db.execute(
        DOCUMENTS + "WHERE d.kind LIKE 'sale%%' AND d.gst_scheme = 'regular' AND d.party_gstin IS NOT NULL "
        # A bill of supply, with nothing on it that has GST, needs none.
        "AND EXISTS (SELECT FROM document_lines l WHERE l.document_id = d.id AND l.gst_bp > 0) "
        "AND d.at >= %s AND d.at < %s ORDER BY d.at, d.number LIMIT 2000", between(start, end),
    ).fetchall()) + with_lines(caller, caller.db.execute(
        # The store that sends the goods makes the invoice.
        TRANSFERS + "AND t.at >= %s AND t.at < %s AND (current_store() IS NULL OR t.from_store = current_store()) ORDER BY t.at",
        between(start, end)).fetchall(), TRANSFER_LINES)
    rows, file = [], []
    for one in documents:
        gaps = missing(one)
        rows.append({key: one[key] for key in ("id", "kind", "number", "at", "party_name", "party_gstin", "total", "irn")}
                    | {"missing": gaps})
        if not gaps and not one["irn"]:
            file.append(invoice(one))
    # Goods worth this much need an e-way bill to travel between states. Inside a state the limit can differ.
    eway = caller.db.execute(
        "SELECT d.id, d.number, d.at, d.party_name, d.total FROM documents d WHERE d.kind = 'sale' AND d.gst_scheme <> 'unregistered' "
        "AND d.total >= %s AND d.at >= %s AND d.at < %s AND EXISTS (SELECT FROM document_lines l JOIN items i ON i.id = l.item_id "
        "  WHERE l.document_id = d.id AND NOT i.is_service) AND NOT EXISTS (SELECT FROM document_codes c WHERE c.document_id = d.id "
        "  AND c.kind = 'eway' AND c.number <> '') ORDER BY d.at DESC LIMIT 200", (EWAY_FROM, *between(start, end))).fetchall()
    # The portal takes a file of one GSTIN at a time.
    files: dict[str, list] = {}
    for one in file:
        files.setdefault(one["SellerDtls"]["Gstin"], []).append(one)
    return {"documents": rows, "file": file, "files": files, "can_send": gstn.ready(caller.db), "eway": eway}


class Trip(BaseModel):
    """What only the person sending the goods knows."""

    to_address: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    to_city: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]
    to_pincode: Annotated[str, Field(pattern=r"^[1-9][0-9]{5}$")]
    km: Annotated[int, Field(ge=0, le=4000)]  # 0 lets the portal work it out
    vehicle: Annotated[str, StringConstraints(strip_whitespace=True, to_upper=True, max_length=15)] = ""
    transporter: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] = ""
    transporter_id: Annotated[str, StringConstraints(strip_whitespace=True, to_upper=True, max_length=15)] = ""


@router.get("/api/eway/{document_id}")
def eway_details(document_id: UUID, caller: SeeTrips):
    """The bill, with the address that the form starts from."""
    one = caller.db.execute(DOCUMENTS + "WHERE d.id = %s AND d.kind = 'sale'", (document_id,)).fetchone()
    if not one:
        raise HTTPException(404, "Not found")
    [one] = with_lines(caller, [one])
    return {
        "number": one["number"], "total": one["total"], "eway": one["eway"], "irn": one["irn"],
        "to_address": one["delivery_address"] or one["address"], "to_city": one["city"], "to_pincode": one["pincode"],
        "missing": [gap for gap in missing(one) if "customer" not in gap],
    }


@router.post("/api/eway/{document_id}/file")
def eway_file(document_id: UUID, body: Trip, caller: EditTrips):
    one = caller.db.execute(DOCUMENTS + "WHERE d.id = %s AND d.kind = 'sale'", (document_id,)).fetchone()
    if not one:
        raise HTTPException(404, "Not found")
    if not one["gstin"]:
        raise HTTPException(409, "Fill in the GSTIN of the business first")
    if not body.vehicle and not body.transporter_id:
        raise HTTPException(422, "Enter the vehicle number, or the transporter's ID")
    [one] = with_lines(caller, [one])
    return waybill(one, body, "INV" if one["cgst"] or one["igst"] else "BIL", 1)


@router.post("/api/transfers/{transfer_id}/eway-file")
def transfer_eway(transfer_id: UUID, body: Trip, caller: Annotated[Caller, needs("stock.transfers.edit")]):
    """For goods that go to another store, with a delivery challan or, for another GSTIN, an invoice."""
    one = caller.db.execute(
        "SELECT t.number, t.at, b.name AS seller, f.gstin, f.state_code, t.to_gstin, s.address AS from_address, s.city AS from_city, "
        "  s.pincode AS from_pincode, coalesce(left(t.to_gstin, 2), '') AS place, coalesce(t.to_gstin, f.gstin) AS party_gstin, o.name AS party_name, 0 AS round_off "
        "FROM transfers t JOIN stores s ON s.id = t.from_store JOIN stores o ON o.id = t.to_store JOIN businesses b ON b.id = t.business_id "
        "JOIN store_tax f ON f.id = s.id WHERE t.id = %s", (transfer_id,)).fetchone()
    if not one:
        raise HTTPException(404, "Not found")
    if not one["gstin"]:
        raise HTTPException(409, "Fill in the GSTIN of the business first")
    if not body.vehicle and not body.transporter_id:
        raise HTTPException(422, "Enter the vehicle number, or the transporter's ID")
    one["lines"] = caller.db.execute(
        "SELECT name, hsn, unit, qty, gst_bp, cgst, sgst, igst, round(coalesce(cost, 0) * qty / 1000.0)::bigint AS taxable "
        "FROM transfer_lines WHERE transfer_id = %s ORDER BY line", (transfer_id,)).fetchall()
    one |= {part: sum(line[part] for line in one["lines"]) for part in ("taxable", "cgst", "sgst", "igst")}
    one["total"] = one["taxable"] + one["cgst"] + one["sgst"] + one["igst"]
    one |= {"address": "-", "city": "---", "pincode": "100000"}
    return waybill(one, body, "INV", 1) if one["to_gstin"] else waybill(one, body, "CHL", 5)  # 5 is "for own use"


def waybill(one: dict, body: Trip, document: str, why: int) -> dict:
    if gaps := [gap for gap in missing(one) if "customer" not in gap]:
        raise HTTPException(409, f"Fill in first: {'; '.join(gaps)}")
    km = body.km or int(body.to_pincode == one["from_pincode"])  # The portal cannot work out a way inside one PIN code.
    state = int(one["state_code"] or one["gstin"][:2])
    to_state = int(one["place"] or state)
    plate = re.sub(r"[^A-Z0-9]", "", body.vehicle)
    return {"version": "1.0.0621", "billLists": [{
        "userGstin": one["gstin"], "supplyType": "O", "subSupplyType": why, "subSupplyDesc": "",
        "docType": document, "docNo": one["number"], "docDate": day(one["at"]),
        "transType": 1, "fromGstin": one["gstin"], "fromTrdName": tidy(one["seller"], 100),
        "fromAddr1": tidy(one["from_address"], 120), "fromAddr2": "", "fromPlace": tidy(one["from_city"], 50),
        "fromPincode": int(one["from_pincode"]), "fromStateCode": state, "actualFromStateCode": state,
        "toGstin": one["party_gstin"] or "URP", "toTrdName": tidy(one["party_name"] or "Customer", 100),
        "toAddr1": tidy(body.to_address, 120), "toAddr2": "", "toPlace": tidy(body.to_city, 50),
        "toPincode": int(body.to_pincode), "toStateCode": to_state, "actualToStateCode": to_state,
        "totalValue": rupees(one["taxable"]), "cgstValue": rupees(one["cgst"]), "sgstValue": rupees(one["sgst"]),
        "igstValue": rupees(one["igst"]), "cessValue": 0, "TotNonAdvolVal": 0, "OthValue": rupees(one["round_off"]),
        "totInvValue": rupees(one["total"]), "transMode": 1, "transDistance": km,
        "transporterName": tidy(body.transporter, 100), "transporterId": body.transporter_id,
        "transDocNo": "", "transDocDate": "", "vehicleNo": plate, "vehicleType": "R",
        "mainHsnCode": int(max(one["lines"], key=lambda line: line["taxable"])["hsn"]),
        "itemList": [
            {"itemNo": place, "productName": tidy(line["name"], 100), "productDesc": tidy(line["name"], 100),
             "hsnCode": int(line["hsn"]), "quantity": line["qty"] / 1000, "qtyUnit": unit_code(line["unit"]),
             "taxableAmount": rupees(line["taxable"]),
             "sgstRate": 0 if line["igst"] else percent(line) / 2, "cgstRate": 0 if line["igst"] else percent(line) / 2,
             "igstRate": percent(line) if line["igst"] else 0, "cessRate": 0, "cessNonAdvol": 0}
            for place, line in enumerate(one["lines"], start=1)
        ],
    }]}


def keep_code(caller: Caller, document_id: UUID, kind: str, code: dict, transfer: bool = False) -> None:
    caller.db.execute(
        f"INSERT INTO document_codes (business_id, {'transfer_id' if transfer else 'document_id'}, kind, number, ack, day, qr, user_id) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
        (caller.business_id, document_id, kind, code["number"], code["ack"], code["day"], code["qr"], caller.user_id),
    )


@router.post("/api/einvoices/{document_id}/send")
def send_invoice(document_id: UUID, caller: Annotated[Caller, needs("billing.einvoices.edit")]):
    """Register this one with the government. It can only be cancelled on the portal, within 24 hours."""
    lock(caller, document_id)
    one = caller.db.execute(
        DOCUMENTS + "WHERE d.id = %s AND d.kind LIKE 'sale%%' AND d.gst_scheme = 'regular' AND d.party_gstin IS NOT NULL",
        (document_id,)).fetchone() or caller.db.execute(TRANSFERS + "AND t.id = %s", (document_id,)).fetchone()
    if not one:
        raise HTTPException(404, "Not found")
    if one["irn"]:
        return {"number": one["irn"]}
    transfer = one["kind"] == "transfer"
    [one] = with_lines(caller, [one], TRANSFER_LINES if transfer else LINES)
    if gaps := missing(one):
        raise HTTPException(409, f"Fill in first: {'; '.join(gaps)}")
    try:
        code = gstn.register(caller, invoice(one))
    except gstn.Refused as problem:
        raise HTTPException(424, f"The government's system refused it: {problem}") from None
    keep_code(caller, document_id, "einvoice", code, transfer)
    return {"number": code["number"]}


@router.post("/api/eway/{document_id}/send")
def send_eway(document_id: UUID, body: Trip, caller: EditTrips):
    """An e-way bill for a bill that has its e-invoice already."""
    lock(caller, document_id)
    one = caller.db.execute(DOCUMENTS + "WHERE d.id = %s AND d.kind = 'sale'", (document_id,)).fetchone()
    if not one:
        raise HTTPException(404, "Not found")
    if one["eway"]:
        return {"number": one["eway"]}
    if not one["irn"]:
        raise HTTPException(409, "Only a bill with an e-invoice can be sent this way. Save the file for the portal instead.")
    if not body.vehicle and not body.transporter_id:
        raise HTTPException(422, "Enter the vehicle number, or the transporter's ID")
    plate = re.sub(r"[^A-Z0-9]", "", body.vehicle)
    trip = {"Distance": body.km, "TransMode": "1"} | (
        {"VehNo": plate, "VehType": "R"} if plate else {}) | (
        {"TransId": body.transporter_id, "TransName": tidy(body.transporter, 100)} if body.transporter_id else {}) | {
        "ExpShipDtls": {"Addr1": tidy(body.to_address, 100), "Loc": tidy(body.to_city, 100), "Pin": int(body.to_pincode),
                        "Stcd": one["place"] or one["state_code"]}}
    try:
        code = gstn.eway(caller, one["gstin"], one["irn"], trip)
    except gstn.Refused as problem:
        raise HTTPException(424, f"The government's system refused it: {problem}") from None
    keep_code(caller, document_id, "eway", code)
    return {"number": code["number"]}


class Code(BaseModel):
    kind: Literal["einvoice", "eway"]
    number: Annotated[str, StringConstraints(strip_whitespace=True, max_length=64)]
    ack: Annotated[str, StringConstraints(strip_whitespace=True, max_length=20, pattern=r"^[0-9]*$")] = ""
    day: date | None = None
    qr: Annotated[str, StringConstraints(strip_whitespace=True, max_length=3000)] = ""


@router.post("/api/documents/{document_id}/codes", status_code=204)
def add_code(
    document_id: UUID, body: Code,
    caller: Annotated[Caller, needs("billing.einvoices.edit", "billing.ewaybills.edit")],
):
    """Keep the number that a portal gave. An empty number takes a wrong one back."""
    if not caller.can("billing.einvoices.edit" if body.kind == "einvoice" else "billing.ewaybills.edit"):
        raise HTTPException(403, "Your role or plan does not allow this")
    shape = r"[0-9a-fA-F]{64}" if body.kind == "einvoice" else r"[0-9]{12}"
    if body.number and not re.fullmatch(shape, body.number):
        raise HTTPException(422, "An IRN has 64 letters and digits" if body.kind == "einvoice"
                            else "An e-way bill number has 12 digits")
    transfer = not caller.db.execute("SELECT 1 FROM documents WHERE id = %s AND kind LIKE 'sale%%'", (document_id,)).fetchone()
    if transfer and not caller.db.execute("SELECT 1 FROM transfers WHERE id = %s AND gstin IS NOT NULL", (document_id,)).fetchone():
        raise HTTPException(404, "Not found")
    keep_code(caller, document_id, body.kind, body.model_dump(), transfer)
