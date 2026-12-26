"""Phone numbers: normalisation, country resolution, masking.

Pure. No I/O.

The sidecars carry ``reg_country`` values like ``107``, ``117``, ``70`` and one ``?``
(docs/ANALYSIS.md F3), so the number itself is the source of truth and the sidecar is
provenance only (B4). ``phonenumbers`` also resolves NANP area codes, which is what
closes R4 — the predecessor refused to guess and left those accounts untargetable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

import phonenumbers

from .states import CountrySource

_DIGITS = re.compile(r"\D+")
_ISO2 = re.compile(r"^[A-Za-z]{2}$")

#: Countries that changed their name after the CLDR snapshot bundled with `phonenumbers`.
#:
#: The library's geocoder still answers "Swaziland" for SZ, and the browser's own
#: `Intl.DisplayNames` — which the price matrix uses — answers "Eswatini". So Inventory and
#: Sales printed one name for a country while Prices and the Dashboard printed another, about
#: the same rows, in the same app (§131). An operator holding Eswatini stock had to know that
#: the two words meant one country.
#:
#: Only genuine **renames** are listed. The library also words a few names differently from
#: CLDR — "Congo" for CG, "Vatican" for VA, a straight apostrophe in Côte d'Ivoire — and
#: chasing those would be maintaining a copy of CLDR by hand, which is the table this module
#: was written to avoid. A rename is different in kind: the old word is wrong, not merely
#: styled differently, and there are five of them.
_RENAMED = {
    "SZ": "Eswatini",  # 2018, from Swaziland
    "MK": "North Macedonia",  # 2019, from Macedonia
    "TR": "Türkiye",  # 2022, from Turkey
    "CZ": "Czechia",  # the short-form name, ISO 3166 since 2016
    "CV": "Cabo Verde",  # 2013
}


@lru_cache(maxsize=512)
def country_name(iso: str | None) -> str | None:
    """``es`` -> ``Spain``. English, from the same library that resolved the code.

    Cached: the inventory table asks for the same thirty names a thousand times.
    """
    if not iso or not _ISO2.match(iso):
        return None
    region = iso.upper()
    if (renamed := _RENAMED.get(region)) is not None:
        return renamed
    try:
        from phonenumbers import geocoder

        example = phonenumbers.example_number(region)
        if example is not None:
            name = geocoder.country_name_for_number(example, "en")
            if name:
                return name
    except Exception:  # pragma: no cover - a missing name must never break a listing
        pass
    return None


@lru_cache(maxsize=512)
def dial_code_for(iso: str | None) -> str | None:
    """``es`` -> ``+34``. For rows that carry a country but no number (price lists)."""
    if not iso or not _ISO2.match(iso):
        return None
    code = phonenumbers.country_code_for_region(iso.upper())
    return f"+{code}" if code else None


def normalise_phone(raw: str) -> str:
    """``+90 537 619 5445`` / ``905376195445.session`` -> ``905376195445``.

    E.164 digits, no ``+``, no separators. This is the account's identity (B1).
    """
    return _DIGITS.sub("", raw or "")


#: How many closing digits decide that two spellings are one number.
_TAIL = 8


def same_number(one: str, other: str) -> bool:
    """Whether two spellings name one phone number.

    Not plain equality, because one number is written more than one way, and Telegram does
    not always write it the way a file name does: Mexico's mobile ``1`` after the ``52``
    (dropped in 2019, still on accounts made before), Argentina's ``9``, Brazil's ninth digit.
    Each of those changes digits *in front of* the subscriber's own, so the closing eight are
    what is compared — the part that tells two SIMs of one batch apart, and the part no
    country's renumbering has touched.

    Used where calling two numbers *different* costs stock (review I7), so it errs towards
    *the same*. It is not an identity: the account's number is still the file's (B1).
    """
    a, b = normalise_phone(one), normalise_phone(other)
    if a == b:
        return True
    if len(a) < _TAIL or len(b) < _TAIL:
        return False
    return a[-_TAIL:] == b[-_TAIL:]


def is_plausible(phone: str) -> bool:
    return 6 <= len(phone) <= 15 and phone.isdigit()


def mask(phone: str) -> str:
    """``905376195445`` -> ``90537…445``. What the UI shows by default (I7 adjacent)."""
    if len(phone) <= 8:
        return phone
    return f"{phone[:5]}…{phone[-3:]}"


def mask_in(text: str, phone: str) -> str:
    """``text`` with ``phone`` in it as :func:`mask` shows it, however its digits are spaced.

    For a buyer's own words about a number, where the number itself is known: only that number is
    looked for, so a date or a price beside it is left as the buyer wrote it.
    """
    return re.sub(r"[\s().-]*".join(map(re.escape, phone)), mask(phone), text)


@dataclass(frozen=True, slots=True)
class ResolvedCountry:
    iso: str | None
    dial_code: str | None
    source: CountrySource


def resolve_country(phone: str, sidecar_country: str | None = None) -> ResolvedCountry:
    """Resolve a country from the number, falling back to a *valid* sidecar ISO code.

    Returns ``AMBIGUOUS`` rather than guessing. An account with no reliable country is
    still sellable in an all-countries run; it is only excluded from targeted ones.
    """
    parsed = None
    try:
        parsed = phonenumbers.parse(f"+{phone}", None)
    except phonenumbers.NumberParseException:
        parsed = None

    dial_code = f"+{parsed.country_code}" if parsed else None

    if parsed is not None:
        region = phonenumbers.region_code_for_number(parsed)
        if region and region != "ZZ":
            return ResolvedCountry(region.lower(), dial_code, CountrySource.E164)

    sidecar = (sidecar_country or "").strip()
    if _ISO2.match(sidecar):
        return ResolvedCountry(sidecar.lower(), dial_code, CountrySource.SIDECAR)

    return ResolvedCountry(None, dial_code, CountrySource.AMBIGUOUS)
