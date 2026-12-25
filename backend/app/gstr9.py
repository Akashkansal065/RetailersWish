"""The working sheet for GSTR-9, the yearly return, by its own table numbers."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from app.core import Caller, every_store, needs
from app.insights import TAXES, add, on_portal, signed
from app.registrations import chosen, registrations
from app.reports import gst_figures

router = APIRouter()

EXEMPT_UP_TO = 2_00_00_000_00  # notification 15/2025: up to 2 crore a year nobody has to file it


def rate_rows(rows: list[dict], sign: int = 1) -> dict:
    return add(*(signed(row, sign) for row in rows if row["gst_bp"]))


@router.get("/api/reports/gstr9")
def gstr9(caller: Annotated[Caller, needs("reports.gst.view")], year: Annotated[int, Query(ge=2017, le=2100)], gstin: str | None = None):
    """year is the one in which the financial year starts. Only a worksheet: the returns filed for the months decide."""
    if caller.db.execute("SELECT gst_scheme FROM businesses").fetchone()["gst_scheme"] != "regular":
        raise HTTPException(409, "GSTR-9 is for a shop under the regular GST scheme")
    start, end = date(year, 4, 1), date(year + 1, 3, 31)
    own = chosen(caller, gstin)
    with every_store(caller):
        figures = gst_figures(caller, start, end, own)
        back = caller.db.execute(
            "SELECT coalesce(sum(cgst), 0)::bigint AS cgst, coalesce(sum(sgst), 0)::bigint AS sgst, coalesce(sum(igst), 0)::bigint AS igst "
            "FROM credit_reversals WHERE day BETWEEN %(start)s AND %(end)s "
            "AND (%(own)s::text IS NULL OR gstin = %(own)s OR (gstin IS NULL AND %(main)s))",
            {"start": start, "end": end, "own": own and own["gstin"], "main": own and own["main"]}).fetchone()
        months = [date(year + (month < 4), month, 1) for month in (*range(4, 13), 1, 2, 3)]
        portal = [found for first, last in zip(months, [*months[1:], date(year + 1, 4, 1)], strict=True)
                  if (found := on_portal(caller, first, date.fromordinal(last.toordinal() - 1), own))]
    # 4A is net of its notes. Those to registered buyers have rows of their own.
    to_public = add(rate_rows(figures["b2c"]), rate_rows(figures["b2c_large"]), rate_rows(figures["b2c_large_debits"]),
                    rate_rows(figures["b2c_large_returns"], -1))
    bills, credits, debits = rate_rows(figures["b2b"]), rate_rows(figures["b2b_returns"]), rate_rows(figures["b2b_debits"])
    reverse = add(*(signed(row) for row in figures["expenses"] if row["reverse"]))
    taxed = add(to_public, bills, signed(credits, -1), debits, reverse)
    without = {kind: sum(row["taxable"] for row in figures["zero"] if row["no_gst"] == kind) for kind in ("exempt", "nil", "outside")}
    claimed = [row for row in figures["expenses"] if row["claimed"]]
    credit = {
        "goods": rate_rows(figures["purchases"]),
        "reverse": add(*(signed(row) for row in claimed if row["reverse"])),
        "expenses": add(*(signed(row) for row in claimed if not row["reverse"])),
    }
    given_back = {"taxable": 0, **back}
    turnover = taxed["taxable"] - reverse["taxable"] + sum(without.values())
    return {
        "gstins": registrations(caller), "gstin": own and own["gstin"], "start": start, "end": end,
        "to_public": to_public, "bills": bills, "reverse": reverse, "credits": credits, "debits": debits, "taxed": taxed,
        "without": without, "turnover": turnover, "may_skip": turnover <= EXEMPT_UP_TO,
        "credit": credit, "credit_all": add(*credit.values()), "given_back": given_back,
        "credit_left": add(*credit.values(), signed(given_back, -1)),
        # Only the months whose GSTR-2B file was added.
        "portal": {"months": len(portal), **{tax: sum(one["claim"][tax] for one in portal) for tax in TAXES}} if portal else None,
        "hsn": figures["hsn"],
    }
