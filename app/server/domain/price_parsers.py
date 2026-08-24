"""Reading what a buyer pays.

Pure. No I/O. Three formats, all captured verbatim from the operator's own Telegram and
kept as fixtures in ``tests/fixtures/prices/``:

    🇺🇿+998–UZ: 0.40$          TG-Lion  /list → Sell
    🇰🇬+996–KG: 0.80$ → Full   TG-Lion  — capacity is published *inside* the price list
    🇽🇰XK +383 → $1            TG GET   /cap
    +7 | 🇷🇺 | Russia | 1.4$   TG-Lion  channel post

Two rules that are not negotiable, because a mis-parsed price silently mis-routes every
account:

* **The dial code and the ISO letters must agree.** `+7` is both RU and KZ, `+1` is a dozen
  territories, `+599` is BQ and CW. When a line's two halves disagree, the line is rejected
  rather than guessed.
* **Prices are integer cents.** `1.2$` is 120. Never a float, never 12.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import phonenumbers

from .money import to_cents
from .states import Capacity

#: Regional-indicator pairs render country flags; they carry no information the ISO code
#: does not, and they break naive regexes, so they are stripped first.
_FLAG = re.compile("[\U0001f1e6-\U0001f1ff]{1,2}")

#: ``🇺🇿+998–UZ: 0.40$`` — en dash between the code and the letters, optional ``→ Full``.
_TGLION_LIST = re.compile(
    r"^\+(?P<dial>\d{1,4})\s*[–\-—]\s*(?P<iso>[A-Z]{2})\s*[:：]\s*(?P<amount>[\d.,]+)\s*\$"
    r"(?P<tail>.*)$"
)

#: ``🇽🇰XK +383 → $1``
_TGGET_CAP = re.compile(
    r"^(?P<iso>[A-Z]{2})\s*\+(?P<dial>\d{1,4})\s*(?:→|->)\s*\$?(?P<amount>[\d.,]+)\s*\$?"
)

#: ``+7 | 🇷🇺 | Russia | 1.4$`` — pipe-separated, with a variable number of fields.
_CHANNEL_DIAL = re.compile(r"^\+(?P<dial>\d{1,4})$")
_CHANNEL_AMOUNT = re.compile(r"^(?P<amount>[\d.,]+)\s*\$$")

_FULL = re.compile(r"(?:→|->)\s*full\b", re.I)

#: How many accounts a buyer still wants. A list that publishes a quantity is telling you
#: the size of the opportunity, not just its price — 40 wanted at $0.55 deserves more
#: attention than 2 wanted at $0.90. NewOne's exact wording is not captured yet (**Q5**),
#: so several shapes are accepted, and a missing quantity stays **unknown** rather than
#: becoming zero: "not published" and "none wanted" are different facts.
_QTY = re.compile(
    r"(?:"
    r"\bx\s*(?P<x>\d{1,6})\b"
    r"|\((?P<paren>\d{1,6})\s*(?:pcs|pc|qty|acc\w*)?\)"
    r"|\b(?P<n>\d{1,6})\s*(?:pcs|pc|qty|accounts?|acc)\b"
    r"|\b(?:qty|quantity|need|needed|want|limit|stock|left)\s*[:=]?\s*(?P<kw>\d{1,6})\b"
    r")",
    re.I,
)


@dataclass(frozen=True, slots=True)
class PriceQuote:
    country_iso: str
    dial_code: str
    price_cents: int
    capacity: Capacity = Capacity.UNKNOWN
    qty_wanted: int | None = None
    """How many the buyer still wants, when the list says. ``None`` means not published —
    which is different from zero, and is never treated as "none wanted"."""
    raw: str = ""


@dataclass(frozen=True, slots=True)
class PriceListResult:
    quotes: list[PriceQuote]
    unparsed: list[str]
    """Lines that looked like prices and were not understood. They go to review; they never
    overwrite a good price (**B29**)."""

    @property
    def ok(self) -> bool:
        return bool(self.quotes)


def _quantity(text: str, *, after: str = "") -> int | None:
    """Read a quantity, but only from the part of the line that is not the price.

    Searching the whole line would read the cents of ``0.40$`` as a quantity, so the caller
    passes the tail after the amount.
    """
    match = _QTY.search(after or text)
    if match is None:
        return None
    for group in ("x", "paren", "n", "kw"):
        value = match.group(group)
        if value is not None:
            number = int(value)
            return number if 0 <= number <= 100_000 else None
    return None


def _strip_flags(line: str) -> str:
    return _FLAG.sub("", line).strip()


def iso_from_flag(text: str) -> str | None:
    """A flag emoji *is* an ISO code.

    Regional-indicator symbols are the two letters offset into a private range, so
    ``🇴🇲`` carries ``OM`` exactly. Decoding it beats guessing from a calling code that
    several countries share.
    """
    match = _FLAG.search(text)
    if match is None or len(match.group(0)) != 2:
        return None
    letters = "".join(chr(ord(ch) - 0x1F1E6 + ord("A")) for ch in match.group(0))
    return letters.lower() if letters.isalpha() else None


def _dial_matches_iso(dial: str, iso: str) -> bool:
    """Does this ISO code actually use this calling code?

    ``phonenumbers`` knows; guessing does not. A line whose halves disagree is a line we
    have misread, and a misread price routes stock to the wrong buyer.
    """
    try:
        expected = phonenumbers.country_code_for_region(iso.upper())
    except Exception:  # pragma: no cover - defensive
        return False
    if not expected:
        return False
    return str(expected) == dial.lstrip("+")


def _iso_from_dial(dial: str) -> str | None:
    """Only when a calling code belongs to exactly one region."""
    try:
        regions = phonenumbers.region_codes_for_country_code(int(dial))
    except (ValueError, TypeError):  # pragma: no cover
        return None
    real = [r for r in regions if r and r != "ZZ"]
    return real[0].lower() if len(real) == 1 else None


def parse_line(line: str) -> PriceQuote | None:
    """Read one price line in any of the three known formats."""
    if not line or not line.strip():
        return None
    raw = line.strip()
    text = _strip_flags(raw)
    capacity = Capacity.FULL if _FULL.search(text) else Capacity.UNKNOWN

    if (m := _TGLION_LIST.match(text)) is not None:
        iso, dial = m.group("iso").lower(), m.group("dial")
        if not _dial_matches_iso(dial, iso):
            return None
        cents = to_cents(f"{m.group('amount')}$")
        if cents is None:
            return None
        tail = m.group("tail")
        tail_full = Capacity.FULL if _FULL.search(tail) else Capacity.OPEN
        qty = _quantity(raw, after=tail)
        if qty == 0:
            tail_full = Capacity.FULL
        return PriceQuote(iso, f"+{dial}", cents, tail_full, qty, raw)

    if (m := _TGGET_CAP.match(text)) is not None:
        iso, dial = m.group("iso").lower(), m.group("dial")
        if not _dial_matches_iso(dial, iso):
            return None
        cents = to_cents(f"${m.group('amount')}")
        if cents is None:
            return None
        qty = _quantity(raw, after=text[m.end() :])
        return PriceQuote(iso, f"+{dial}", cents, Capacity.FULL if qty == 0 else capacity, qty, raw)

    if "|" in raw:
        fields = [f.strip() for f in raw.split("|")]
        dial_match = _CHANNEL_DIAL.match(_strip_flags(fields[0]))
        amount_match = _CHANNEL_AMOUNT.match(_strip_flags(fields[-1]))
        if dial_match and amount_match:
            dial = dial_match.group("dial")
            # The flag carries the ISO code; the calling code alone may not.
            iso = iso_from_flag(raw) or _iso_from_dial(dial)
            if iso is None:
                return None
            if not _dial_matches_iso(dial, iso):
                return None
            cents = to_cents(f"{amount_match.group('amount')}$")
            if cents is None:
                return None
            # Middle fields carry the country name and, on some channels, the quantity.
            qty = _quantity(raw, after=" | ".join(fields[1:-1]))
            return PriceQuote(
                iso, f"+{dial}", cents, Capacity.FULL if qty == 0 else capacity, qty, raw
            )

    return None


#: A line worth complaining about: it has a currency mark and a dial code, so it *meant*
#: to be a price. Anything else is prose and is ignored silently.
_LOOKS_LIKE_PRICE = re.compile(r"\+\d{1,4}.*[\d.,]+\s*\$|\$\s*[\d.,]+")


def parse_price_list(text: str) -> PriceListResult:
    quotes: dict[str, PriceQuote] = {}
    unparsed: list[str] = []

    for line in text.splitlines():
        quote = parse_line(line)
        if quote is not None:
            quotes[quote.country_iso] = quote
        elif _LOOKS_LIKE_PRICE.search(_strip_flags(line)):
            unparsed.append(line.strip()[:200])

    return PriceListResult(quotes=list(quotes.values()), unparsed=unparsed)
