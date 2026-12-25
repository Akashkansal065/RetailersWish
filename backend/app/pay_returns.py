"""Income tax on salaries, and the lists for the PF, ESI and income tax returns.

The tax is only an estimate for the shop to check with its accountant, who then enters the
amount for each month in the employee's salary. It knows the new regime alone.
"""

from datetime import date, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException

from app.core import Caller, needs, today
from app.employees import Month, find_employee, month_days
from app.payroll import PF_BP, PF_CEILING, RUPEE, SLIP, to_rupee, up_to_rupee

router = APIRouter()

See = Annotated[Caller, needs("staff.salaries.view")]

# The new regime for the year from April 2026: (up to, percent), in rupees.
TAX_YEAR = 2026
SLABS = ((400_000, 0), (800_000, 5), (1_200_000, 10), (1_600_000, 15), (2_000_000, 20), (2_400_000, 25), (None, 30))
STANDARD_DEDUCTION = 75_000
FREE_UP_TO = 1_200_000  # No tax up to here, and just above it never more than what is above it.
CESS = 4  # percent
EPS_BP = 833  # The part of the shop's PF that goes to the pension.


def yearly_tax(income: int) -> int:
    """The tax in rupees on a year's salary in rupees, before surcharge for very high pay."""
    taxable = max(income - STANDARD_DEDUCTION, 0)
    if taxable <= FREE_UP_TO:
        return 0
    tax, below = 0, 0
    for up_to, percent in SLABS:
        top = taxable if up_to is None else min(taxable, up_to)
        tax += max(top - below, 0) * percent
        below = up_to or taxable
    tax = min(tax // 100, taxable - FREE_UP_TO)
    return round(tax * (100 + CESS) / 100)


@router.get("/api/employees/{employee_id}/tax")
def estimate(employee_id: UUID, caller: See):
    """What is left of this year's tax, spread over the months that are left."""
    person = find_employee(caller, employee_id)
    now = today()
    start = date(now.year if now.month >= 4 else now.year - 1, 4, 1)
    end = date(start.year + 1, 3, 31)
    made = caller.db.execute(
        SLIP + "AND p.employee_id = %s AND p.month >= %s", (employee_id, start)).fetchall()
    terms = caller.db.execute(
        "SELECT pay_type, amount FROM pay_terms WHERE employee_id = %s AND starts <= %s ORDER BY starts DESC, seq DESC LIMIT 1",
        (employee_id, now)).fetchone()
    if not terms:
        raise HTTPException(409, "Set the salary first")
    monthly = terms["amount"] if terms["pay_type"] == "monthly" else terms["amount"] * 26
    done = {row["month"] for row in made}
    # Months that are over and have no payslip here, such as those before this software, were paid as well.
    month, last, left, assumed = max(start, person["joined"].replace(day=1)), person["left_on"] or end, 0, 0
    while month <= min(end, last):
        if f"{month:%Y-%m}" not in done:
            left, assumed = (left, assumed + 1) if month < now.replace(day=1) else (left + 1, assumed)
        month = (month + timedelta(days=32)).replace(day=1)
    earned = sum(row["gross"] for row in made)
    income = (earned + monthly * (left + assumed)) // RUPEE
    tax, taken = yearly_tax(income), sum(row["tds"] for row in made) // RUPEE
    return {
        "year": f"{start.year}-{(start.year + 1) % 100:02d}", "income": income * RUPEE, "tax": tax * RUPEE,
        "taken": taken * RUPEE, "months_left": left, "months_assumed": assumed, "known": start.year == TAX_YEAR,
        "monthly": up_to_rupee(max(tax - taken, 0) * RUPEE, left) if left else 0,
    }


@router.get("/api/pay-returns")
def returns(month: Month, caller: See):
    """Everything for the returns of one month, from its payslips. "ecr" is the text file for
    the EPFO's site, with whole rupees."""
    first, last = month_days(month)
    rows = caller.db.execute(
        "SELECT e.name, e.uan, e.esi_number, e.pan, e.left_on, p.* FROM (" + SLIP + "AND p.month = %s) x "
        "JOIN payslips p ON p.id = x.id JOIN employees e ON e.id = p.employee_id ORDER BY e.name, e.id", (first,),
    ).fetchall()
    ecr, esi, tax, gaps = [], [], [], []
    for row in rows:
        # Older payslips did not keep the wages, but PF is a fixed share of them.
        wages = row["wages"] if row["wages"] is not None else row["pf"] * 10000 // PF_BP or row["gross"]
        absent = last.day - row["half_days"] // 2
        if row["pf"]:
            counted = min(wages, PF_CEILING)
            pension = to_rupee(counted * EPS_BP, 10000)
            if row["uan"]:
                ecr.append("#~#".join(str(part) for part in (
                    row["uan"], " ".join(row["name"].upper().split()), row["gross"] // RUPEE, counted // RUPEE,
                    counted // RUPEE, counted // RUPEE, row["pf"] // RUPEE, pension // RUPEE,
                    (row["employer_pf"] - pension) // RUPEE, max(absent, 0), 0)))
            else:
                gaps.append(f"{row['name']} has no UAN, so the PF file leaves them out")
        if row["esi"] or row["employer_esi"]:
            esi.append({
                "number": row["esi_number"], "name": row["name"], "days": (row["half_days"] + 1) // 2,
                "wages": wages, "esi": row["esi"], "employer_esi": row["employer_esi"],
                "left_on": row["left_on"] if row["left_on"] and row["left_on"] <= last else None})
            if not row["esi_number"]:
                gaps.append(f"{row['name']} has no ESI number")
        if row["tds"]:
            tax.append({"pan": row["pan"], "name": row["name"], "gross": row["gross"], "tds": row["tds"]})
            if not row["pan"]:
                gaps.append(f"{row['name']} has no PAN. Without it the law asks for more tax to be taken off.")
    return {
        "payslips": len(rows), "ecr": "\n".join(ecr), "esi": esi, "tax": tax, "gaps": gaps,
        "sums": {part: sum(row[part] for row in rows) for part in (
            "pf", "employer_pf", "esi", "employer_esi", "ptax", "tds")},
    }
