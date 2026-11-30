"""What makes a bundle an account (H-21): the importer's rules, where the hub can use them.

The same rules the desktop app's importer keeps (`app/server/domain/phones.py`: the number is
the file's digits, plausible at 6 to 15 digits, two spellings one number when their closing
eight agree; the importer's pairing of a `.session` with its `.json`):

- **one** ``.session`` file -- a Telethon session, which is SQLite -- and at most one ``.json``
  sidecar with the same name; nothing else in the bundle;
- the number is the session file's name, as digits, and plausible;
- a sidecar is a JSON object, and the number it names, if it names one, is the same number:
  if not, the bundle is **quarantined** for a person to look at, not thrown away;
- the country comes from the number (libphonenumber), never from an address.

Pure: no database, no files. Kept in the hub's own package because the hub's image carries
`app/hub` and nothing else (H-15); the desktop app takes these rules over when it takes its
accounts from the hub (H-32).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

import phonenumbers

SQLITE_MAGIC = b"SQLite format 3\x00"
MAX_SESSION_BYTES = 16 * 1024**2
MAX_SIDECAR_BYTES = 64 * 1024
_DIGITS = re.compile(r"\D+")
_TAIL = 8
#: Keys a sidecar may name the number under.
_PHONE_KEYS = ("phone", "phone_number", "number")


@dataclass(frozen=True, slots=True)
class Verdict:
    """What a bundle is: an ``account`` (with its number and country), ``rejected`` or
    ``quarantined`` (with the reason, a sentence)."""

    kind: str
    phone: str | None = None
    country: str | None = None
    reason: str | None = None


def digits(raw: str) -> str:
    return _DIGITS.sub("", raw or "")


def plausible(phone: str) -> bool:
    # ASCII digits only: `isdigit` takes ٣ and ३ too, which no number is written in, and the
    # hub seals a number as ASCII -- one in other digits failed the whole batch it came in
    # (the audit of 2026-11-30, H-INTAKE-6).
    return 6 <= len(phone) <= 15 and phone.isascii() and phone.isdigit()


def same_number(one: str, other: str) -> bool:
    a, b = digits(one), digits(other)
    if a == b:
        return True
    return len(a) >= _TAIL and len(b) >= _TAIL and a[-_TAIL:] == b[-_TAIL:]


def country_of(phone: str) -> str | None:
    """The number's country as ISO 3166 alpha-2, or None when libphonenumber cannot say."""
    try:
        region = phonenumbers.region_code_for_number(phonenumbers.parse("+" + phone))
    except phonenumbers.NumberParseException:
        return None
    # A number with no country -- +888 (Telegram's own anonymous numbers), +882, +883, +870 --
    # is given the region "001", which is no country code and does not fit the column for
    # one: kept as it came, it failed the whole batch at the worker, every time it was sent.
    return region if region and len(region) == 2 and region.isalpha() and region != "ZZ" else None


def _rejected(reason: str) -> Verdict:
    return Verdict(kind="rejected", reason=reason)


def judge(files: list[tuple[str, bytes]]) -> Verdict:
    """What a bundle's files are, by the importer's rules."""
    sessions = [(name, data) for name, data in files if name.lower().endswith(".session")]
    sidecars = [(name, data) for name, data in files if name.lower().endswith(".json")]
    others = [name for name, _ in files if not name.lower().endswith((".session", ".json"))]
    if others:
        return _rejected(f"The bundle holds a file that is not an account's: {others[0][:40]}.")
    if len(sessions) != 1:
        return _rejected("A bundle holds exactly one .session file.")
    if len(sidecars) > 1:
        return _rejected("A bundle holds at most one .json file.")
    session_name, session = sessions[0]
    stem = session_name[: -len(".session")]
    phone = digits(stem)
    if not plausible(phone) or phone != stem.lstrip("+"):
        return _rejected("The session file's name is not a phone number.")
    if len(session) > MAX_SESSION_BYTES:
        return _rejected("The session file is larger than any session.")
    if not session.startswith(SQLITE_MAGIC):
        return _rejected("The session file is not a Telethon session.")
    if sidecars:
        sidecar_name, sidecar = sidecars[0]
        if sidecar_name[: -len(".json")] != stem:
            return _rejected("The .json file does not have the session file's name.")
        if len(sidecar) > MAX_SIDECAR_BYTES:
            return _rejected("The .json file is larger than any sidecar.")
        try:
            data: Any = json.loads(sidecar)
        except (ValueError, RecursionError):  # nested past what the parser follows
            return _rejected("The .json file is not JSON.")
        if not isinstance(data, dict):
            return _rejected("The .json file is not a sidecar.")
        named = next((str(data[key]) for key in _PHONE_KEYS if data.get(key)), None)
        if named is not None and not same_number(named, phone):
            return Verdict(
                kind="quarantined",
                phone=phone,
                country=country_of(phone),
                reason="The .json file names another number than the session file.",
            )
    return Verdict(kind="account", phone=phone, country=country_of(phone))
