"""Reading what a buyer pays.

Pure. No I/O. Four formats, all captured verbatim from the operator's own Telegram and
kept as fixtures in ``tests/fixtures/prices/``:

    [🇺🇿]+998–UZ: 0.40$          TG-Lion  /list → Sell
    [🇰🇬]+996–KG: 0.80$ → Full   TG-Lion  — capacity is published *inside* the price list
    🇽🇰XK +383 → $1              TG GET   /cap
    +7 | 🇷🇺 | Russia | 1.4$     TG-Lion  channel post — the amount is last
    62 | 🇮🇩 | Indonesia | 0.20$  TG-Lion  channel post — same shape, dial code with no ``+``
    +964 | Iraq | 2.00$ | 🇮🇶     NewOne   channel post — the *flag* is last

The two channel shapes are the same idea with the columns swapped, so the pipe format is
read by *finding* the dial code and the amount among the fields rather than by counting
from either end. Assuming a position is what left NewOne with 68 unreadable lines and no
prices at all.

Two rules that are not negotiable, because a mis-parsed price silently mis-routes every
account:

* **The dial code and the ISO letters must agree.** `+7` is both RU and KZ, `+1` is a dozen
  territories, `+599` is BQ and CW. When a line's two halves disagree, the line is rejected
  rather than guessed. The one licence: a NANP territory printed with its area code
  attached — TG-Lion writes Puerto Rico `+1787` and Bermuda `+14` — still agrees, because
  the country's real code is the prefix and the letters are unambiguous.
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

#: What a removed flag leaves behind. TG-Lion brackets every flag — ``[🇺🇿]+998–UZ: 0.40$``
#: — so stripping it leaves ``[]`` in front of a pattern anchored on the ``+``. That empty
#: pair is why the whole TG-Lion list read as zero prices and zero complaints.
_EMPTY_BRACKETS = re.compile(r"[\[(]\s*[\])]")

#: ``🇺🇿+998–UZ: 0.40$`` — en dash between the code and the letters, optional ``→ Full``.
_TGLION_LIST = re.compile(
    r"^\+(?P<dial>\d{1,4})\s*[–\-—]\s*(?P<iso>[A-Z]{2})\s*[:：]\s*(?P<amount>[\d.,]+)\s*\$"
    r"(?P<tail>.*)$"
)

#: ``🇽🇰XK +383 → $1``
_TGGET_CAP = re.compile(
    r"^(?P<iso>[A-Z]{2})\s*\+(?P<dial>\d{1,4})\s*(?:→|->)\s*\$?(?P<amount>[\d.,]+)\s*\$?"
)

#: ``1-🇫🇰 +500-FK: $8`` — BOT - STAR's ``/cap``.
#:
#: The same colon shape as TG-Lion's list, with two differences that were enough to make the
#: whole list unreadable: every line is numbered (``1-``, ``29-``), and the currency mark sits
#: *in front of* the amount. ``_strip_leading_junk`` already removes the ordinal, so only the
#: dollar's side differs — ``$8`` where TG-Lion writes ``0.40$``. Kept as its own pattern
#: rather than making the ``$`` optional on both sides of ``_TGLION_LIST``, because a regex
#: that accepts a currency mark anywhere also accepts lines neither buyer sends, and this
#: file's contract is that every format here was captured verbatim from a real chat.
_BOTSTAR_CAP = re.compile(
    r"^\+(?P<dial>\d{1,4})\s*[–\-—]\s*(?P<iso>[A-Z]{2})\s*[:：]\s*\$\s*(?P<amount>[\d.,]+)"
    r"(?P<tail>.*)$"
)

#: ``-Croatia: 🇭🇷 - $0.80 - +385`` — BOT - STAR's price *channel*, which is not its ``/cap``.
#:
#: The fifth format, and the only one that names the country in words rather than in ISO
#: letters. It has never been read: the channel was attached, the poll ran every sixty
#: seconds, and all thirty-five lines failed every time — so BOT - STAR's column in the price
#: matrix was empty, routing could never rank it, and the bell carried a permanent "prices
#: have gone stale" about a buyer that publishes them continuously.
#:
#: The country **name is deliberately not parsed**. It is prose in an unknown locale, and the
#: two fields that decide anything are already unambiguous: the flag *is* an ISO code
#: (:func:`iso_from_flag`), and the calling code checks it the same way every other format is
#: checked. A line whose flag and dial disagree is a line we have misread.
_BOTSTAR_CHANNEL = re.compile(
    r"^[A-Za-z][^:：]*[:：]\s*[–\-—]\s*\$\s*(?P<amount>[\d.,]+)\s*[–\-—]\s*"
    r"\+(?P<dial>\d{1,4})\s*$"
)

#: ``+7 | 🇷🇺 | Russia | 1.4$`` — pipe-separated, with a variable number of fields. The dial
#: code's ``+`` is optional: TG-Lion's channel prints ``62 | 🇮🇩 | Indonesia | 0.20$`` with the
#: bare code. The ISO-agreement check downstream is what keeps a bare number honest.
_CHANNEL_DIAL = re.compile(r"^\+?(?P<dial>\d{1,4})$")
_CHANNEL_AMOUNT = re.compile(r"^(?P<amount>[\d.,]+)\s*\$$")

#: ``+964 | Iraq | 3.10 | 🇮🇶`` — NewOne drops the currency mark now and then (Iraq at 3.10,
#: 3.25 and 3.35 in the operator's own capture of 2026-08-29). A bare *decimal* is still
#: unmistakably an amount, because a dial code has no point in it; a bare integer without a
#: ``$`` stays ambiguous with the dial code — TG-Lion prints ``62 | 🇮🇩 | Indonesia`` — and is not.
_CHANNEL_BARE_AMOUNT = re.compile(r"^(?P<amount>\d{1,4}[.,]\d{1,2})$")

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


#: A price line begins with a country's ISO letters (arrow/bracket formats) or a ``+dial``
#: (pipe format). Some buyers prepend a stray glyph — TG GET posts ``💩IL +972 → $0.20`` — and
#: a bare emoji or bullet before the first real token used to sink the whole line. Trim any run
#: of leading non-letter, non-``+`` characters (a flag is removed first, separately) so the
#: matchers see the token they expect.
_LEADING_JUNK = re.compile(r"^[^A-Za-z+]+")


def _strip_leading_junk(line: str) -> str:
    return _LEADING_JUNK.sub("", line)


#: The pipe format's first column can be the dial code itself, and TG-Lion's channel prints it
#: without a ``+`` (``62 | 🇮🇩 | Indonesia | 0.20$``). Trimming a leading digit as junk would eat
#: that code, so the pipe path keeps digits and strips only a leading bullet or stray glyph. The
#: ISO/arrow formats keep the stricter strip — a numbered ``1. +998–UZ`` line must lose its ``1.``.
_PIPE_LEADING_JUNK = re.compile(r"^[^A-Za-z+\d]+")


def _strip_pipe_leading(line: str) -> str:
    return _PIPE_LEADING_JUNK.sub("", line)


def _strip_flags(line: str) -> str:
    return _EMPTY_BRACKETS.sub("", _FLAG.sub("", line)).strip()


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


def _agreed_dial(dial: str, iso: str) -> str | None:
    """The country's calling code, when the line's two halves agree — otherwise ``None``.

    ``phonenumbers`` knows which code a region uses; guessing does not. A line whose halves
    disagree is a line we have misread, and a misread price routes stock to the wrong buyer.

    One shape counts as agreement rather than disagreement: a NANP territory printed with
    its area code attached. TG-Lion writes Puerto Rico as ``+1787`` and Bermuda as ``+14``;
    the letters are unambiguous and ``+1`` is still the prefix, so rejecting those would
    drop two real prices to protect against a misread that cannot happen. The canonical code
    is what comes back, so the matrix shows every ``+1`` territory the same way; the line as
    published is kept in ``raw``.
    """
    try:
        expected = phonenumbers.country_code_for_region(iso.upper())
    except Exception:  # pragma: no cover - defensive
        return None
    if not expected:
        return None
    printed, code = dial.lstrip("+"), str(expected)
    return f"+{code}" if printed.startswith(code) else None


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
    text = _strip_leading_junk(_strip_flags(raw))
    capacity = Capacity.FULL if _FULL.search(text) else Capacity.UNKNOWN

    if (m := _TGLION_LIST.match(text)) is not None:
        iso, dial = m.group("iso").lower(), m.group("dial")
        if (code := _agreed_dial(dial, iso)) is None:
            return None
        cents = to_cents(f"{m.group('amount')}$")
        if cents is None:
            return None
        tail = m.group("tail")
        tail_full = Capacity.FULL if _FULL.search(tail) else Capacity.OPEN
        qty = _quantity(raw, after=tail)
        if qty == 0:
            tail_full = Capacity.FULL
        return PriceQuote(iso, code, cents, tail_full, qty, raw)

    if (m := _BOTSTAR_CAP.match(text)) is not None:
        iso, dial = m.group("iso").lower(), m.group("dial")
        if (code := _agreed_dial(dial, iso)) is None:
            return None
        cents = to_cents(f"${m.group('amount')}")
        if cents is None:
            return None
        tail = m.group("tail")
        qty = _quantity(raw, after=tail)
        return PriceQuote(
            iso,
            code,
            cents,
            Capacity.FULL if (qty == 0 or _FULL.search(tail)) else capacity,
            qty,
            raw,
        )

    if (m := _TGGET_CAP.match(text)) is not None:
        iso, dial = m.group("iso").lower(), m.group("dial")
        if (code := _agreed_dial(dial, iso)) is None:
            return None
        cents = to_cents(f"${m.group('amount')}")
        if cents is None:
            return None
        qty = _quantity(raw, after=text[m.end() :])
        return PriceQuote(iso, code, cents, Capacity.FULL if qty == 0 else capacity, qty, raw)

    if (m := _BOTSTAR_CHANNEL.match(text)) is not None:
        # The flag on the *raw* line, before `_strip_flags` took it off. A calling code alone
        # would not do: +1 is twenty territories and +7 is two, so a line naming Kazakhstan
        # would be filed under Russia and its stock routed to whoever pays most for the wrong
        # country. Where the flag is missing the dial code is used only if it is unshared.
        iso = iso_from_flag(raw) or _iso_from_dial(m.group("dial"))
        if iso is None:
            return None
        if (code := _agreed_dial(m.group("dial"), iso)) is None:
            return None
        cents = to_cents(f"${m.group('amount')}")
        if cents is None:
            return None
        return PriceQuote(iso, code, cents, capacity, _quantity(raw), raw)

    if "|" in raw:
        # Keep the trailing flag the pipe format needs, and drop a leading bullet or glyph off
        # the first column (`• +370 | …`) — but not a leading digit, which may be the bare dial
        # code itself (`62 | 🇮🇩 | Indonesia | 0.20$`).
        return _parse_pipe_line(_strip_pipe_leading(raw), capacity)

    return None


def _parse_pipe_line(raw: str, capacity: Capacity) -> PriceQuote | None:
    """``+7 | 🇷🇺 | Russia | 1.4$`` and ``+964 | Iraq | 2.00$ | 🇮🇶`` are one format.

    Two buyers publish the same four columns in different orders, and one of them pads the
    post with a rule of dashes. So the dial code and the amount are *found* rather than
    counted to: the field that is only a calling code, and the field that is only an amount.
    Everything else is prose the quantity may be hiding in.
    """
    dial: str | None = None
    amount: str | None = None
    rest: list[str] = []

    for column in raw.split("|"):
        cleaned = _strip_flags(column)
        if dial is None and (m := _CHANNEL_DIAL.match(cleaned)) is not None:
            dial = m.group("dial")
        elif (amount is None and (m := _CHANNEL_AMOUNT.match(cleaned)) is not None) or (
            amount is None and (m := _CHANNEL_BARE_AMOUNT.match(cleaned)) is not None
        ):
            amount = m.group("amount")
        else:
            rest.append(cleaned)

    if dial is None or amount is None:
        return None

    # The flag carries the ISO code exactly; the calling code alone may not.
    iso = iso_from_flag(raw) or _iso_from_dial(dial)
    if iso is None:
        return None
    if (code := _agreed_dial(dial, iso)) is None:
        return None
    cents = to_cents(f"{amount}$")
    if cents is None:
        return None
    qty = _quantity(raw, after=" | ".join(rest))
    return PriceQuote(iso, code, cents, Capacity.FULL if qty == 0 else capacity, qty, raw)


#: A line worth complaining about: it has a currency mark and a dial code, so it *meant*
#: to be a price. Anything else is prose and is ignored silently.
_LOOKS_LIKE_PRICE = re.compile(r"\+\d{1,4}.*[\d.,]+\s*\$|\$\s*[\d.,]+")

#: ``+0`` is not a calling code. TG GET's ``/cap`` prices thirteen flag-only territories
#: that way — 🇦🇶 Antarctica, 🇪🇺 the EU, 🇺🇳 the UN, 🇧🇻 Bouvet Island — and no phone number
#: can ever carry one. They are skipped in silence rather than flagged: an unreadable line
#: is a line we got wrong and should look at, and these are neither.
_NO_DIAL = re.compile(r"\+0(?!\d)")


def parse_price_list(text: str) -> PriceListResult:
    quotes: dict[str, PriceQuote] = {}
    unparsed: list[str] = []

    for line in text.splitlines():
        quote = parse_line(line)
        if quote is not None:
            quotes[quote.country_iso] = quote
            continue
        stripped = _strip_flags(line)
        if _NO_DIAL.search(stripped):
            continue
        if _LOOKS_LIKE_PRICE.search(stripped):
            unparsed.append(line.strip()[:200])

    return PriceListResult(quotes=list(quotes.values()), unparsed=unparsed)
