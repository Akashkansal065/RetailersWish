"""Input rules shared by the web server and the admin command line."""

from typing import Annotated

from pydantic import BeforeValidator, StringConstraints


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
