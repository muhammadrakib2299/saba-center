"""The vocabulary of the domain.

Two questions, two fields: *does the credential still work* (`Liveness`) and *may we
sell it* (`Availability`). The predecessor answered both with one `status` column plus
the folder name, which is why 7 accounts read ``Free`` inside the ``2fa`` folder and one
carried ``adopted`` — a registration outcome — as a status. See docs/ANALYSIS.md#c3.
"""

from __future__ import annotations

from enum import StrEnum


class Liveness(StrEnum):
    UNKNOWN = "unknown"
    ALIVE = "alive"
    DEAD = "dead"
    BANNED = "banned"


class Availability(StrEnum):
    UNVERIFIED = "unverified"
    SELLABLE = "sellable"
    HELD = "held"
    LOCKED_2FA = "locked_2fa"
    OFFERED = "offered"
    SOLD = "sold"
    QUARANTINED = "quarantined"


class CountrySource(StrEnum):
    E164 = "e164"
    """Derived from the phone number itself — the only trustworthy source (B4)."""
    SIDECAR = "sidecar"
    """Fallback: the sidecar carried a valid ISO code and the number did not resolve."""
    AMBIGUOUS = "ambiguous"
    """Neither resolved. The account is excluded from country-targeted runs (R4)."""


class QuarantineReason(StrEnum):
    ORPHAN_SESSION = "orphan_session"
    ORPHAN_SIDECAR = "orphan_sidecar"
    BAD_SIDECAR = "bad_sidecar"
    BAD_SESSION = "bad_session"
    LEGACY_MARKER = "legacy_marker"
    COLLISION = "collision"


class ImportItemOutcome(StrEnum):
    IMPORTED = "imported"
    DUPLICATE = "duplicate"
    QUARANTINED = "quarantined"
    RESOLVED = "resolved"
    """A quarantined orphan completed by this import (B2)."""


class TaskState(StrEnum):
    PENDING = "pending"
    LEASED = "leased"
    DONE = "done"
    FAILED = "failed"
    DEAD = "dead"


class AccountEventKind(StrEnum):
    IMPORTED = "imported"
    VERIFIED = "verified"
    HELD = "held"
    RELEASED = "released"
    OFFERED = "offered"
    SOLD = "sold"
    SIGNED_OUT = "signed_out"
    QUARANTINED = "quarantined"
    RESOLVED = "resolved"
    PURGED = "purged"


#: Legacy ``status`` values (sidecar) mapped onto the two new fields. The folder an
#: account lived in always wins over this mapping — see docs/MIGRATION.md#4-status-mapping.
LEGACY_STATUS_MAP: dict[str, tuple[Liveness, Availability]] = {
    "free": (Liveness.UNKNOWN, Availability.UNVERIFIED),
    "alive": (Liveness.UNKNOWN, Availability.UNVERIFIED),
    "adopted": (Liveness.UNKNOWN, Availability.UNVERIFIED),
    "2fa": (Liveness.UNKNOWN, Availability.LOCKED_2FA),
    "dead": (Liveness.DEAD, Availability.QUARANTINED),
    "ban": (Liveness.BANNED, Availability.QUARANTINED),
    "banned": (Liveness.BANNED, Availability.QUARANTINED),
    "errorconnection": (Liveness.UNKNOWN, Availability.UNVERIFIED),
}


def map_legacy_status(raw: str | None) -> tuple[Liveness, Availability]:
    """Never trust an inherited claim we can verify ourselves (B3).

    Everything lands as ``unverified``; a proved sign-in is what promotes it.
    """
    if not raw:
        return (Liveness.UNKNOWN, Availability.UNVERIFIED)
    return LEGACY_STATUS_MAP.get(raw.strip().lower(), (Liveness.UNKNOWN, Availability.UNVERIFIED))
