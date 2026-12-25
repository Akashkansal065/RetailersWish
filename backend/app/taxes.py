"""GST sums in whole paise. frontend/src/taxes.ts must give the same answers, and
shared/tax_cases.json checks both."""

from typing import NamedTuple


class Tax(NamedTuple):
    taxable: int
    cgst: int
    sgst: int
    igst: int

    @property
    def total(self) -> int:
        return self.taxable + self.cgst + self.sgst + self.igst


def divide(amount: int, by: int) -> int:
    """Divide two positive whole numbers, rounding half up."""
    return (2 * amount + by) // (2 * by)


def times(price: int, qty: int) -> int:
    """Price of one unit times a quantity in thousandths."""
    return divide(price * qty, 1000)


def split(taxable: int, half: int, interstate: bool) -> Tax:
    # CGST and SGST are always equal, and IGST is their sum.
    return Tax(taxable, 0, 0, 2 * half) if interstate else Tax(taxable, half, half, 0)


def inside(amount: int, gst_bp: int, interstate: bool) -> Tax:
    """The tax contained in a selling price. gst_bp is the rate in hundredths of a percent."""
    half = divide(amount * gst_bp, 2 * (10000 + gst_bp))
    return split(amount - 2 * half, half, interstate)


def on_top(amount: int, gst_bp: int, interstate: bool) -> Tax:
    """The tax added to a supplier's price before tax."""
    return split(amount, divide(amount * gst_bp, 20000), interstate)


def round_off(amount: int) -> int:
    """What to add to reach a whole rupee."""
    return divide(amount, 100) * 100 - amount


def rupees(amount: int) -> str:
    """1234567.5 rupees as ₹12,34,567.50, the way people in India write it."""
    whole, paise = divmod(abs(amount), 100)
    head, tail = str(whole)[:-3], str(whole)[-3:]
    while head:
        head, tail = head[:-2], f"{head[-2:]},{tail}"
    return f"{'-' if amount < 0 else ''}₹{tail}" + (f".{paise:02d}" if paise else "")
