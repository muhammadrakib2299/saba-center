"""Reading what a buyer pays.

Pure. No I/O. Every format captured verbatim from a real chat, most of them kept as fixtures
in ``tests/fixtures/prices/`` and read by ``tests/test_every_buyers_price_list_is_read.py``:

    [🇺🇿]+998–UZ: 0.40$          TG-Lion  /list → Sell
    [🇰🇬]+996–KG: 0.80$ → Full   TG-Lion  — capacity is published *inside* the price list
    🇽🇰XK +383 → $1              TG GET   /cap
    🇫🇰+500 FK → $8              BOT - STAR /cap since 2026-11 — TG GET's arrow, codes swapped
    1-🇫🇰 +500-FK: $8            BOT - STAR /cap before that
    -Croatia: 🇭🇷 - $0.80 - +385  BOT - STAR channel post, the older shape
    +7 | 🇷🇺 | Russia | 1.4$     TG-Lion  channel post — the amount is last
    62 | 🇮🇩 | Indonesia | 0.20$  TG-Lion  channel post — same shape, dial code with no ``+``
    +964 | Iraq | 2.00$ | 🇮🇶     NewOne   channel post — the *flag* is last
    +963 | Syrian  0.85$ | 🇸🇾    NewOne   the name and the amount share a column (§172)
    Saudi Arabia [ 🇸🇦 - +966 ] Open now.
    [ $0.7 | Quantity: +300000 ]  BOT - STAR's channel since 2026-09-04: one country per post,
                                  the country on one line and the price two lines down (§172)
    - $0.60 |  +971 ( AE )        ELITE's channel, one country per post (2026-12-26)
    🌏 - Country - 🇱🇾 Libya - +218
    💰 - Price - 0.5$             SuperReceiver's channel, the same split over two lines, and
    📦- Quantity - 1000           the quantity on a third (2026-12-26)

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
* **Prices are integer cents.** `1.2$` is 120. Never a float, never 12 -- and never 0: a buyer
  that prints ``$0.0`` against a country pays nothing there, which is not buying it
  (:func:`parse_line`).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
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

#: ``🇫🇰+500 FK → $8`` — BOT - STAR's ``/cap`` as it answered from 2026-11-05 at the latest:
#: TG GET's arrow with the two codes the other way round, the dial code first. Its older
#: ``1-🇫🇰 +500-FK: $8`` (``_BOTSTAR_CAP``) is kept for a reply in that shape.
#:
#: Not one line of the new shape matched anything, so every pass reported the whole list
#: unreadable — 212 lines, 0 prices — and routing could not see a buyer that out-paid the other
#: three in sixteen countries (``tests/test_every_buyers_price_list_is_read.py``). Israel's line
#: carries ``💩`` where the flag goes, as TG GET's does; ``_strip_leading_junk`` takes it off.
_BOTSTAR_ARROW = re.compile(
    r"^\+(?P<dial>\d{1,4})\s*(?P<iso>[A-Z]{2})\s*(?:→|->)\s*\$?(?P<amount>[\d.,]+)\s*\$?"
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

#: ``Syrian  0.85$`` — NewOne prints the country's name and the amount in one column now
#: and then (Syria, 2026-09-05), where every other line gives the amount a column of its own.
#: The amount is still unmistakable at the end of a field of letters; the name stays prose.
_CHANNEL_NAME_AMOUNT = re.compile(r"^(?P<name>[A-Za-z][A-Za-z .'\-]*?)\s+(?P<amount>[\d.,]+)\s*\$$")

#: ``Saudi Arabia [ 🇸🇦 - +966 ] Open now.`` — the first line of BOT - STAR's channel post since
#: 2026-09-04, one country per post. The flag and the dial are the two facts; the name and
#: the *Open now* are prose. Matched on the raw line, because the flag is what carries the
#: country and ``_strip_flags`` would take it away.
_BOTSTAR_HEADER = re.compile(
    r"^(?P<name>[A-Za-z][^\[\]]*?)\s*\[\s*(?P<flag>[\U0001f1e6-\U0001f1ff]{2})\s*[–\-—]\s*"
    r"\+(?P<dial>\d{1,4})\s*\]"
)

#: ``[ $0.7 | Quantity: +300000 ]`` — the price line of that same post, two lines below the
#: header, with no country of its own. On its own it is unreadable, and was reported so; read
#: under the header above it, it is the price.
_BOTSTAR_BRACKET_PRICE = re.compile(
    r"^\[\s*\$\s*(?P<amount>[\d.,]+)\s*(?:\|\s*(?P<tail>[^\]]*))?\]"
)

#: ``- $0.60 |  +971 ( AE )`` — the price line of ELITE's channel post, whole on one line. The
#: country's name and flag stand two lines above it and are not needed: the letters say which
#: of the countries behind a shared ``+1`` it is.
_ELITE_CHANNEL = re.compile(
    r"^[\s–\-—]*\$\s*(?P<amount>[\d.,]+)\s*\|\s*\+(?P<dial>\d{1,4})\s*"
    r"\(\s*(?P<iso>[A-Z]{2})\s*\)\s*$"
)

#: ``🌏 - Country - 🇱🇾 Libya - +218``, and under it ``💰 - Price - 0.5$`` — SuperReceiver's
#: channel, one country per post. Matched on the raw line, for its flag, as BOT - STAR's is.
_SUPER_HEADER = re.compile(
    r"^\W*?Country\s*[–\-—]\s*(?P<flag>[\U0001f1e6-\U0001f1ff]{2})[^+]*\+(?P<dial>\d{1,4})\s*$"
)
_SUPER_PRICE = re.compile(r"^\W*Price\s*[–\-—]\s*(?P<amount>[\d.,]+)\s*\$\s*$")
#: The same line with its amount in anything but dollars, ``Price - 0.5 USDT``: a price that is
#: reported and not read. Searched for, because the report carries the country's line before it.
_SUPER_PRICE_UNREAD = re.compile(r"\bPrice\s*[–\-—]\s*\d[\d.,]*\s*[^\s\d%]{0,5}\s*$")

#: Stands between two posts that are read as one list (:func:`as_one_list`).
_NEXT_POST = "\u241e"

#: ``-Quantity: +500  - Code: DO - time 3600`` — the line under a BOT - STAR channel price in
#: the older post shape. It names the quantity the price line did not, and the ISO letters
#: it belongs to, which is how it is kept from being attached to the wrong country.
#: ``📦- Quantity - 1000`` is SuperReceiver's and ``- Stock: 1000 • Time: 3600s .`` is ELITE's.
_QUANTITY_LINE = re.compile(r"^\W*(?:quantity|stock)\s*[:=–\-—]?\s*\+?(?P<qty>\d{1,7})\b", re.I)
_QUANTITY_CODE = re.compile(r"\bcode\s*[:=]?\s*(?P<iso>[A-Za-z]{2})\b", re.I)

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
    r"|\b(?:qty|quantity|need|needed|want|limit|stock|left)\s*[:=]?\s*\+?(?P<kw>\d{1,7})\b"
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
    required_prefix: str = ""
    """The dialling prefix this buyer will actually accept for the country, when it
    publishes one — and it is **not always the dial code**. A mini-app buyer sends
    ``require_phone_prefix`` beside every price: Kazakhstan is listed under ``+7`` and takes
    only ``+77``, and four countries differ (BM, DO, KZ, VG). Empty means *no rule
    published*, which is every price read off a chat message or a channel post, and never
    means "nothing is accepted".

    **Last on purpose.** Every text parser in this module builds a quote positionally and
    ends on ``raw``; a field inserted above it silently takes the raw line's place and
    leaves ``raw`` empty. Anything added here goes after it."""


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
            # BOT - STAR publishes ``Quantity: +300000``; a million is still a quantity, ten
            # million is a typo or a phone number.
            return number if 0 <= number <= 1_000_000 else None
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


#: A calling code as a line prints it: a plus and one to four digits, and no more digits
#: after — ``+300000`` is BOT - STAR's quantity, not a code.
_ANY_DIAL = re.compile(r"\+(\d{1,4})(?!\d)")


def countries_named(line: str) -> set[str]:
    """Every country a line could be about, read or not: its flags, and each region its
    calling codes belong to.

    For a line the parser could **not** read (review **P4**). Such a line still says which
    country it is — and in a buyer's whole list, a country named by an unread line is not a
    country the buyer left out. Generous on purpose: a code that several regions share
    (``+7``, ``+1``, ``+44``) names all of them, and a code printed with an area code on it
    (``+1787``) names its whole code. This is only ever used to *not* conclude something.
    """
    named: set[str] = set()
    for flag in _FLAG.findall(line):
        if (iso := iso_from_flag(flag)) is not None:
            named.add(iso)
    for digits in _ANY_DIAL.findall(line):
        # The longest leading run that is a calling code: 998 → 998, 1787 → 1, 77 → 7.
        for size in (3, 2, 1):
            try:
                regions = phonenumbers.region_codes_for_country_code(int(digits[:size]))
            except (ValueError, TypeError):  # pragma: no cover - defensive
                regions = ()
            real = {region.lower() for region in regions if region and region != "ZZ"}
            if real:
                named |= real
                break
    return named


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
    """Read one price line in any of the formats listed at the top of this module.

    A line that reads whole and names no money is **not a price**. BOT - STAR's ``/cap`` has
    printed ``🇲🇦+212 MA → $0.0`` since 2026-11-05 at the latest, and TG GET's ``🇪🇬EG +20 →
    $0.0``; read as prices, each was one on the books at zero, which the Prices page could only
    draw as *unreadable* (its guard for "a parse failure wearing a number") and which routing
    could rank. A buyer that pays nothing for a country is not buying it, so the country is
    left out of the list it came in, and the delisting sweep says so (2026-11-29).
    """
    quote = _read_line(line)
    return quote if quote is not None and quote.price_cents > 0 else None


def _read_line(line: str) -> PriceQuote | None:
    """:func:`parse_line` with a zero kept, for :func:`parse_price_list`: a line that read as
    nothing is not a price, and is not a line that could not be read either."""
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

    # TG GET's arrow and BOT - STAR's are one shape with the two codes swapped; each reads the
    # same way once matched, and the dial code and the letters still have to agree.
    if (m := _TGGET_CAP.match(text) or _BOTSTAR_ARROW.match(text)) is not None:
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

    if (m := _ELITE_CHANNEL.match(raw)) is not None:
        iso = m.group("iso").lower()
        if (code := _agreed_dial(m.group("dial"), iso)) is None:
            return None
        cents = to_cents(f"${m.group('amount')}")
        if cents is None:
            return None
        return PriceQuote(iso, code, cents, capacity, None, raw)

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
        elif amount is None and (m := _CHANNEL_NAME_AMOUNT.match(cleaned)) is not None:
            # ``Syrian  0.85$``: the amount at the end of a field of letters; the letters
            # stay prose, where the quantity may be hiding.
            amount = m.group("amount")
            rest.append(m.group("name"))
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
#:
#: The comment said so and the pattern did not: its second half took *any* dollar figure, so a
#: buyer's channel talking about money came to the operator as price lines the parser could
#: not read. All three open on center.sabamobela.com on 2026-11-29 were TG-LioN's posts -- a
#: reward (``$5``), a leaders' contest (``$4100``) and a bulk-sale advert (``Price $0.18``) --
#: and not one named a country. A figure after the currency mark now counts beside a calling
#: code only, as the comment always said; the two shapes whose country is on another line by
#: design, BOT - STAR's ``[ $0.7 | Quantity: +300000 ]`` and SuperReceiver's ``Price - 0.5$``,
#: are still reported arriving without it.
_DIAL_THEN_AMOUNT = re.compile(r"\+\d{1,4}.*[\d.,]+\s*\$")
_MARK_THEN_AMOUNT = re.compile(r"\$\s*[\d.,]+")


def looks_like_price(line: str) -> bool:
    """Whether a line the parser did not read *meant* to be a price, and so is reported.

    ``pricing._retire_learned`` asks it too: an alert whose line this no longer takes for a
    price is answered, the way one whose line the parser has learned to read is.
    """
    text = _strip_flags(line)
    if _DIAL_THEN_AMOUNT.search(text):
        return True
    if _MARK_THEN_AMOUNT.search(text) and _ANY_DIAL.search(text):
        return True
    return _price_alone(text) is not None or _SUPER_PRICE_UNREAD.search(text) is not None


#: ``+0`` is not a calling code. TG GET's ``/cap`` prices thirteen flag-only territories
#: that way — 🇦🇶 Antarctica, 🇪🇺 the EU, 🇺🇳 the UN, 🇧🇻 Bouvet Island — and no phone number
#: can ever carry one. They are skipped in silence rather than flagged: an unreadable line
#: is a line we got wrong and should look at, and these are neither.
_NO_DIAL = re.compile(r"\+0(?!\d)")


def _header(line: str) -> tuple[str, str | None, str] | None:
    """``Saudi Arabia [ 🇸🇦 - +966 ] Open now.`` → ``(iso, dial, raw)``, or nothing.

    The dial is ``None`` where it disagrees with the flag: SuperReceiver prints Cayman as
    ``+345``, its area code. The price under it is then reported with this line in front of it,
    so the alert says which country it was.
    """
    raw = line.strip()
    m = _BOTSTAR_HEADER.match(raw) or _SUPER_HEADER.match(raw)
    if m is None:
        return None
    iso = iso_from_flag(m.group("flag"))
    if iso is None:
        return None
    return iso, _agreed_dial(m.group("dial"), iso), raw


def _price_alone(text: str) -> re.Match[str] | None:
    """A price line that leaves its country to the line above it."""
    return _BOTSTAR_BRACKET_PRICE.match(text.strip()) or _SUPER_PRICE.match(text.strip())


def as_one_list(posts: Iterable[str]) -> str:
    """Several posts as one text for :func:`parse_price_list`, which forgets the country between two.

    A channel prints one country per post. Joined with a line break alone, a header without a
    price took the next post's, and a quantity went to the country of the post before.
    """
    return f"\n{_NEXT_POST}\n".join(posts)


def parse_price_list(text: str) -> PriceListResult:
    """Every price in a message, and every line that looked like one and was not read.

    Line by line, with two lines of memory (§172). BOT - STAR's channel, and SuperReceiver's,
    print one country per post and split it across lines — the country on one, ``[ $0.7 | Quantity: +300000 ]`` two
    below — so a header with no price is held until its price line arrives; and the older
    post shape puts the quantity on the line *after* the price, so a ``-Quantity:`` line is
    attached to the quote above it when its ``Code:`` agrees. Everything else is as before:
    a line that parses is a quote, a line that looked like a price and did not is reported.
    A line that reads as a price of nothing is neither (:func:`parse_line`).

    **Whatever is not read ends the memory.** A new header, a price that could not be read and
    the end of a post (:func:`as_one_list`) all forget the last country, so that a quantity under
    them, *0* among them, is never given to it.
    """
    quotes: dict[str, PriceQuote] = {}
    unparsed: list[str] = []
    pending: tuple[str, str | None, str] | None = None
    last_iso: str | None = None

    for line in text.splitlines():
        if line == _NEXT_POST:
            last_iso, pending = None, None
            continue
        quote = _read_line(line)
        if quote is not None:
            if quote.price_cents > 0:
                quotes[quote.country_iso] = quote
            else:
                # Read, and not a price (`parse_line`): the country is left out of this list, and
                # a later line pricing nothing takes back an earlier one, as a later price would.
                quotes.pop(quote.country_iso, None)
            last_iso, pending = quote.country_iso, None
            continue
        if (header := _header(line)) is not None:
            last_iso, pending = None, header
            continue
        stripped = _strip_flags(line)
        price = _price_alone(stripped)
        unread = price is None and _SUPER_PRICE_UNREAD.search(stripped) is not None
        if unread or (price is not None and (pending is None or pending[1] is None)):
            # No country, one whose flag and calling code disagree, or an amount in another
            # currency. The quantity under it is not the last country's either.
            unparsed.append(f"{pending[2] if pending else ''} {line.strip()}".strip()[:200])
            last_iso, pending = None, None
            continue
        if pending is not None and price is not None:
            iso, code, head = pending
            cents = to_cents(f"${price.group('amount')}")
            if cents == 0:
                # The post prices its country at nothing: read, and not a price (`parse_line`).
                quotes.pop(iso, None)
                last_iso, pending = iso, None
                continue
            if cents is not None:
                qty = _quantity(price.groupdict().get("tail") or "")
                quotes[iso] = PriceQuote(
                    iso,
                    code,
                    cents,
                    Capacity.FULL if qty == 0 else Capacity.UNKNOWN,
                    qty,
                    f"{head} · {line.strip()}",
                )
                last_iso, pending = iso, None
                continue
        if last_iso is not None and (q := _QUANTITY_LINE.match(stripped)) is not None:
            code_match = _QUANTITY_CODE.search(stripped)
            if code_match is None or code_match.group("iso").lower() == last_iso:
                qty = int(q.group("qty"))
                if qty <= 1_000_000 and last_iso in quotes:
                    old = quotes[last_iso]
                    quotes[last_iso] = PriceQuote(
                        old.country_iso,
                        old.dial_code,
                        old.price_cents,
                        Capacity.FULL if qty == 0 else old.capacity,
                        qty,
                        old.raw,
                    )
                continue
        if _NO_DIAL.search(stripped):
            continue
        if looks_like_price(line):
            unparsed.append(line.strip()[:200])
            last_iso = None

    return PriceListResult(quotes=list(quotes.values()), unparsed=unparsed)
