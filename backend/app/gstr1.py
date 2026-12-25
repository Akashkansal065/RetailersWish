"""GSTR-1 as the JSON file that the GST portal takes under "Prepare offline"."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, HTTPException

from app.core import IST, Caller, every_store, needs
from app.registrations import chosen
from app.reports import gst_figures

router = APIRouter()

# The unit codes that the portal knows, and what shops often write instead.
UNITS = {
    "BAG", "BAL", "BDL", "BKL", "BOU", "BOX", "BTL", "BUN", "CAN", "CBM", "CCM", "CMS", "CTN",
    "DOZ", "DRM", "GGK", "GMS", "GRS", "GYD", "KGS", "KLR", "KME", "LTR", "MLT", "MTR", "MTS",
    "NOS", "OTH", "PAC", "PCS", "PRS", "QTL", "ROL", "SET", "SQF", "SQM", "SQY", "TBS", "TGM",
    "THD", "TON", "TUB", "UGS", "UNT", "YDS",
}
OTHER_NAMES = {
    "PC": "PCS", "PIECE": "PCS", "KG": "KGS", "KILO": "KGS", "G": "GMS", "GM": "GMS", "GRAM": "GMS",
    "L": "LTR", "LT": "LTR", "LITRE": "LTR", "ML": "MLT", "M": "MTR", "METER": "MTR", "MT": "MTS", "TONNE": "MTS",
    "PKT": "PAC", "PACK": "PAC", "PAIR": "PRS", "PR": "PRS", "DOZEN": "DOZ", "DZ": "DOZ", "NO": "NOS",
    "BOTTLE": "BTL", "ROLL": "ROL", "UNIT": "UNT", "SQFT": "SQF", "CM": "CMS",
}
DOCUMENTS = {"sale": 1, "transfer": 1, "self": 2, "sale_debit": 4, "sale_return": 5, "sale_credit": 5}


def unit_code(unit: str) -> str:
    unit = unit.strip().upper().rstrip(".")
    return unit if unit in UNITS else OTHER_NAMES.get(unit, "OTH")


def rupees(paise: int) -> float:
    return round(paise / 100, 2)


def taxes(row: dict) -> dict:
    """Only the taxes that fit the kind of sale, as the portal wants them."""
    names = {"iamt": "igst"} if row["igst"] else {"camt": "cgst", "samt": "sgst"}
    return {
        "txval": rupees(row["taxable"]), **{to: rupees(row[part]) for to, part in names.items()},
        "csamt": 0,
    }


def percent(row: dict) -> float:
    rate = row["gst_bp"] / 100
    return int(rate) if rate == int(rate) else rate


def invoices(rows: list[dict], shop_state: str) -> list[dict]:
    """One entry for each document, with a part for each GST rate."""
    found: dict[str, dict] = {}
    for row in rows:
        if not row["gst_bp"]:
            continue  # Goods without GST are only added up, in table 8.
        one = found.setdefault(row["number"], {
            "number": row["number"], "day": f"{row['at'].astimezone(IST):%d-%m-%Y}", "val": rupees(row["total"]),
            "pos": row["place"] or shop_state, "gstin": row["party_gstin"], "itms": [],
        })
        one["itms"].append({
            "num": len(one["itms"]) + 1, "itm_det": {"rt": percent(row), **taxes(row)},
        })
    return list(found.values())


def grouped(entries: list[dict], by: str, name: str, inside: str) -> list[dict]:
    """[{by: ..., inside: [...]}] as the portal nests it."""
    found: dict[str, list] = {}
    for one in entries:
        found.setdefault(one[by], []).append(one["entry"])
    return [{name: key, inside: rows} for key, rows in found.items()]


def make(figures: dict, gstin: str, state: str, end: date) -> dict:
    def bill(one: dict, **more) -> dict:
        return {"inum": one["number"], "idt": one["day"], "val": one["val"], **more, "itms": one["itms"]}

    def note(one: dict, kind: str, **more) -> dict:
        return {"ntty": kind, "nt_num": one["number"], "nt_dt": one["day"], "val": one["val"],
                "pos": one["pos"], **more, "itms": one["itms"]}

    regular = {"rchrg": "N", "inv_typ": "R"}
    b2b = [one | {"entry": bill(one, pos=one["pos"], **regular)} for one in invoices(figures["b2b"], state)]
    large = [one | {"entry": bill(one)} for one in invoices(figures["b2c_large"], state)]
    notes = [
        one | {"entry": note(one, kind, **regular)}
        for kind, part in (("C", "b2b_returns"), ("D", "b2b_debits")) for one in invoices(figures[part], state)
    ]
    large_notes = [
        {"typ": "B2CL", **note(one, kind)}
        for kind, part in (("C", "b2c_large_returns"), ("D", "b2c_large_debits"))
        for one in invoices(figures[part], state)
    ]
    file = {
        "gstin": gstin, "fp": f"{end:%m%Y}", "version": "GST3.2.1", "hash": "hash",
        "b2b": grouped(b2b, "gstin", "ctin", "inv"), "b2cl": grouped(large, "pos", "pos", "inv"),
        "b2cs": [
            {"sply_ty": "INTRA" if (row["place"] or state) == state else "INTER", "typ": "OE",
             "pos": row["place"] or state, "rt": percent(row), **taxes(row)}
            for row in figures["b2c"] if row["gst_bp"] and row["taxable"]
        ],
        "cdnr": grouped(notes, "gstin", "ctin", "nt"), "cdnur": large_notes,
        "nil": {"inv": without_gst(figures, state)}, "hsn": by_hsn(figures["hsn"]),
        "doc_issue": {"doc_det": issued(figures["documents"])},
    }
    empty = {"nil": "inv", "doc_issue": "doc_det"}
    return {key: value for key, value in file.items()
            if value and not (key in empty and not value[empty[key]])}


def without_gst(figures: dict, state: str) -> list[dict]:
    """Table 8: goods at 0%, by who bought them and where they went."""
    sums: dict[str, dict[str, int]] = {}
    for row in figures["zero"]:
        key = ("INTRA" if (row["place"] or state) == state else "INTR") + row["buyer"]
        one = sums.setdefault(key, {"nil": 0, "exempt": 0, "outside": 0})
        one[row["no_gst"]] += row["taxable"]
    return [
        {"sply_ty": key, "nil_amt": rupees(one["nil"]), "expt_amt": rupees(one["exempt"]), "ngsup_amt": rupees(one["outside"])}
        for key, one in sums.items() if any(one.values())
    ]


def by_hsn(rows: list[dict]) -> dict:
    tables: dict[str, dict] = {"B2B": {}, "B2C": {}}
    for row in rows:
        if not row["hsn"]:
            continue
        service = row["hsn"].startswith("99")
        unit = "NA" if service else unit_code(row["unit"])
        same = tables[row["buyer"]].setdefault((row["hsn"], unit, row["gst_bp"]), {
            "hsn": row["hsn"], "unit": unit, "gst_bp": row["gst_bp"], "qty": 0,
            "taxable": 0, "cgst": 0, "sgst": 0, "igst": 0,
        })
        for part in ("taxable", "cgst", "sgst", "igst", *(() if service else ("qty",))):
            same[part] += row[part]
    return {
        f"hsn_{buyer.lower()}": [
            {"num": number, "hsn_sc": row["hsn"], "desc": "", "uqc": row["unit"],
             "qty": round(row["qty"] / 1000, 2), "rt": percent(row), "txval": rupees(row["taxable"]),
             "iamt": rupees(row["igst"]), "camt": rupees(row["cgst"]), "samt": rupees(row["sgst"]), "csamt": 0}
            for number, row in enumerate(table.values(), start=1)
        ]
        for buyer, table in tables.items() if table
    }


def issued(rows: list[dict]) -> list[dict]:
    found: dict[int, list] = {}
    for row in rows:
        series = found.setdefault(DOCUMENTS[row["kind"]], [])
        series.append({
            "num": len(series) + 1, "from": row["first"], "to": row["last"],
            "totnum": row["count"] + row["missing"], "cancel": row["missing"], "net_issue": row["count"],
        })
    return [{"doc_num": number, "docs": docs} for number, docs in sorted(found.items())]


def look_at(figures: dict, start: date, end: date, digits: int = 4) -> list[str]:
    """What the shop should put right before it files."""
    problems = []
    no_code = sum(row["taxable"] for row in figures["hsn"] if not 4 <= len(row["hsn"]) <= 8)
    if no_code:
        problems.append(f"Goods worth ₹{no_code / 100:,.2f} have no HSN code of 4 to 8 digits. "
                        "Add the codes to the items. The HSN table misses goods without one.")
    odd = sorted({row["hsn"] for row in figures["hsn"] if len(row["hsn"]) in (5, 7) or 4 <= len(row["hsn"]) < digits})
    if odd:
        problems.append(f"HSN codes have 4, 6 or 8 digits, and yours need at least {digits}. Look at {', '.join(odd[:10])}.")
    missing = sum(row["missing"] for row in figures["documents"] if row["kind"] not in ("self", "transfer"))
    if missing:
        problems.append(f"{missing} bill numbers are missing from the series. The file calls them cancelled. "
                        "Check that every counter has sent its bills.")
    if figures["late"]["count"]:
        problems.append(f"{figures['late']['count']} credit notes came after the cut-off and are left out.")
    if start.day != 1 or (end.month, end.year) not in ((start.month, start.year), quarter_end(start)):
        problems.append("The return is for a whole month, or for a quarter. This period is neither.")
    return problems


def quarter_end(start: date) -> tuple[int, int]:
    return (start.month + 2, start.year) if start.month in (1, 4, 7, 10) else (0, 0)


@router.get("/api/reports/gstr1")
def gstr1(start: date, end: date, caller: Annotated[Caller, needs("reports.gst.view")], gstin: str | None = None):
    business = caller.db.execute("SELECT gstin, state_code, gst_scheme, hsn_digits FROM businesses").fetchone()
    if business["gst_scheme"] != "regular" or not business["gstin"]:
        raise HTTPException(409, "GSTR-1 is for a shop under the regular GST scheme with its GSTIN filled in")
    own = chosen(caller, gstin) or business
    with every_store(caller):
        figures = gst_figures(caller, start, end, own if own is not business else None)
    state = own["state_code"] or own["gstin"][:2]
    return {"file": make(figures, own["gstin"], state, end), "problems": look_at(figures, start, end, business["hsn_digits"])}
