"""Input rules shared by the web server and the admin command line."""

import re
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, BeforeValidator, Field, StringConstraints


def _tidy(change):
    """Trim and change case before the pattern is checked, so "Ravi " is accepted as "ravi"."""
    return BeforeValidator(lambda value: change(value.strip()) if isinstance(value, str) else value)


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Address = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]
Password = Annotated[str, StringConstraints(min_length=8, max_length=200)]
ShopCode = Annotated[str, _tidy(str.lower), StringConstraints(pattern=r"^[a-z0-9-]{3,40}$")]
Username = Annotated[str, _tidy(str.lower), StringConstraints(pattern=r"^[a-z0-9._-]{2,40}$")]
# The shape of a GST number. It does not prove that the number is registered.
Gstin = Annotated[
    str,
    _tidy(str.upper),
    StringConstraints(pattern=r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$"),
]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]
City = Annotated[str, StringConstraints(strip_whitespace=True, max_length=50)]
Pincode = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^([1-9][0-9]{5})?$")]
Phone = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9+ -]{0,20}$")]
StateCode = Annotated[str, StringConstraints(pattern=r"^([0-9]{2})?$")]
# Paise, up to 10 crore rupees for one unit, and thousandths, up to 10 lakh units.
Paise = Annotated[int, Field(ge=0, le=10_000_000_000)]
Qty = Annotated[int, Field(gt=0, le=1_000_000_000)]
Free = Annotated[int, Field(ge=0, le=1_000_000_000)]
Licence = Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)]
# The largest amount for one document, 1,000 crore rupees. It keeps every sum exact
# in the browser, where whole numbers are safe up to about 9,000 times this.
MAX_AMOUNT = 1_000_000_000_000
Email = Annotated[str, _tidy(str.lower), StringConstraints(
    max_length=200, pattern=r"^([^@\s]+@[^@\s]+\.[^@\s]+)?$",
)]

# How many of each add-on
Addons = Annotated[dict[UUID, Annotated[int, Field(ge=1, le=1000)]], Field(max_length=50)]

# ---- Addresses that someone signs in with. These have to be exact. ----

def exact_email(text: str) -> str:
    if not re.fullmatch(r"[a-z0-9._%+'-]+@[a-z0-9-]+(\.[a-z0-9-]+)+", text):
        raise ValueError("this is not a complete email address")
    return text


LoginEmail = Annotated[
    str, _tidy(str.lower), StringConstraints(max_length=200), AfterValidator(exact_email)]


def indian_mobile(text: str) -> str:
    """"98110 22222", "098110-22222" and "+91 98110 22222" are all +919811022222."""
    digits = re.sub(r"[\s()-]", "", text)
    match = re.fullmatch(r"(?:\+?91|0)?([6-9][0-9]{9})", digits)
    if not match:
        raise ValueError("this is not an Indian mobile number with 10 digits")
    return f"+91{match[1]}"


LoginPhone = Annotated[str, StringConstraints(max_length=30), AfterValidator(indian_mobile)]


def rupees(paise: int) -> str:
    """₹1,23,456.50, with commas as India writes them."""
    whole, part = divmod(abs(paise), 100)
    text = str(whole)
    head, tail = text[:-3], text[-3:]
    while head:
        head, tail = head[:-2], f"{head[-2:]},{tail}"
    return f"{'-' if paise < 0 else ''}₹{tail}" + (f".{part:02d}" if part else "")
