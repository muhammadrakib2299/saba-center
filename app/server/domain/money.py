"""Money. Integer cents, always.

Twenty of the predecessor's sixty-two sales stored a price only inside a chat message, so
the amount had to be re-derived by regex at read time (**F4**). Here every amount is parsed
once, at the moment it is observed, into an integer — and `Decimal` does the parsing so
``0.1 + 0.2`` never becomes a rounding argument.

Pure. No I/O.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

#: ``1$`` · ``0.65$`` · ``$0.45`` · ``1.2 $`` · ``USD 14.90`` · ``14.90 USD``
_AMOUNT = re.compile(
    r"(?:(?P<pre>[$]|USD)\s*)?(?P<num>\d+(?:[.,]\d{1,2})?)\s*(?P<post>[$]|USD)?",
    re.IGNORECASE,
)


def to_cents(value: str | float | Decimal | None) -> int | None:
    """``"0.65$"`` → 65. Returns ``None`` when there is no amount to read.

    Never guesses: a string with no number at all yields ``None`` rather than zero, because
    "no price" and "free" are different facts.
    """
    if value is None:
        return None
    if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
        return int((Decimal(str(value)) * 100).to_integral_value())

    match = _AMOUNT.search(str(value))
    if match is None:
        return None
    if not (match.group("pre") or match.group("post")):
        # A bare number is only money if the caller said so; require a currency mark.
        return None
    try:
        return int((Decimal(match.group("num").replace(",", ".")) * 100).to_integral_value())
    except InvalidOperation:  # pragma: no cover - guarded by the regex
        return None


def bare_to_cents(value: str | None) -> int | None:
    """For fields that are known to be money without carrying a currency mark —
    ``Price ( 0.65 )``."""
    if value is None:
        return None
    match = re.search(r"\d+(?:[.,]\d{1,2})?", str(value))
    if match is None:
        return None
    try:
        return int((Decimal(match.group(0).replace(",", ".")) * 100).to_integral_value())
    except InvalidOperation:  # pragma: no cover
        return None


def format_cents(cents: int | None, currency: str = "USD") -> str:
    if cents is None:
        return "—"
    sign = "-" if cents < 0 else ""
    symbol = "$" if currency == "USD" else f"{currency} "
    return f"{sign}{symbol}{abs(cents) // 100}.{abs(cents) % 100:02d}"
