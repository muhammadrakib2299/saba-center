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


@lru_cache(maxsize=512)
def country_name(iso: str | None) -> str | None:
    """``es`` -> ``Spain``. English, from the same library that resolved the code.

    Cached: the inventory table asks for the same thirty names a thousand times.
    """
    if not iso or not _ISO2.match(iso):
        return None
    region = iso.upper()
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


def is_plausible(phone: str) -> bool:
    return 6 <= len(phone) <= 15 and phone.isdigit()


def mask(phone: str) -> str:
    """``905376195445`` -> ``90537…445``. What the UI shows by default (I7 adjacent)."""
    if len(phone) <= 8:
        return phone
    return f"{phone[:5]}…{phone[-3:]}"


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
