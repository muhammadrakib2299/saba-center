"""Turning a buyer's reply into a verdict.

Pure. No I/O. This is the function that decides whether a credential is destroyed, so it
is small, ordered, data-driven and exhaustively testable.

**The order is fixed in code, not by priority numbers** (**B10**). A duplicate line also
contains failure words; testing failures first swallows the whole duplicate category and
those accounts are never signed out. The predecessor documented this in one paragraph, and
that paragraph is the most valuable thing inherited from it.

**Unknown is the default and it is never destructive** (**B9**). Anything the markers have
not been taught to read leaves the account exactly where it was and puts the text in front
of a human.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from hashlib import sha256

from .buyer_messages import EventKind, parse_event
from .states import Verdict

#: Evaluation order. Not configurable, not sortable, not a priority column.
KIND_ORDER: tuple[str, ...] = (
    "duplicate",
    "blocked",
    "needs_2fa",
    "country_full",
    "failed",
    "rejected",
    "sold",
)

KIND_VERDICT: dict[str, Verdict] = {
    "duplicate": Verdict.DUPLICATE,
    "blocked": Verdict.BLOCKED,
    "needs_2fa": Verdict.NEEDS_2FA,
    "country_full": Verdict.COUNTRY_FULL,
    "failed": Verdict.FAILED,
    "rejected": Verdict.REJECTED,
    "sold": Verdict.SOLD,
}


@dataclass(frozen=True, slots=True)
class Marker:
    id: int
    kind: str
    pattern: str
    is_regex: bool = False
    enabled: bool = True

    def matches(self, text: str) -> bool:
        if not self.enabled or not self.pattern:
            return False
        if self.is_regex:
            try:
                return re.search(self.pattern, text, re.I | re.S) is not None
            except re.error:
                return False  # a broken pattern matches nothing; it never crashes a run
        return self.pattern.lower() in text.lower()


@dataclass(frozen=True, slots=True)
class Classification:
    verdict: Verdict
    matched_marker_id: int | None = None
    matched_kind: str | None = None
    price_cents: int | None = None
    quoted_price_cents: int | None = None
    verification_seconds: int | None = None
    phone: str = ""
    reason: str = ""

    @property
    def is_destructive(self) -> bool:
        return self.verdict in (Verdict.SOLD, Verdict.DUPLICATE)


def rules_version(markers: list[Marker], dialogue: object = None) -> str:
    """A stable fingerprint of the rules in force.

    Stamped on every offer, so a verdict can always be traced to the rules that produced
    it — and a bad marker edit can be traced to the sales it affected (**N4**).
    """
    payload = "|".join(
        f"{m.id}:{m.kind}:{int(m.is_regex)}:{m.pattern}"
        for m in sorted(markers, key=lambda m: m.id)
        if m.enabled
    )
    payload += f"||{dialogue!r}" if dialogue is not None else ""
    return sha256(payload.encode("utf-8")).hexdigest()[:16]


def classify(text: str, markers: list[Marker], *, expect_phone: str = "") -> Classification:
    """Read one reply. Returns ``unknown`` unless a marker says otherwise.

    ``expect_phone`` is the number the reply is supposed to be *about*. Both chat buyers
    confirm accounts unprompted, one line each, so an unrelated ``Congrats +<other> Add 1$``
    routinely lands in the window we are waiting in. A marker matches the words, not the
    number — so without this the reply would be read as *our* sale, and the door would open
    on the wrong credential.

    The rule is the one ``_handover_acknowledged`` already applies to receipts: a message
    that names a *different* account tells us nothing about this one, so it classifies as
    ``unknown`` and changes nothing. A message that names no account at all is still judged
    on its words — "This country is full" is about the offer in hand.
    """
    if not text or not text.strip():
        return Classification(Verdict.UNKNOWN, reason="empty reply")

    # Facts first: the price, the deadline and the phone come from the buyer's own format,
    # not from a marker. Markers decide *what happened*, not *how much*.
    event = parse_event(text)

    if expect_phone and event is not None and event.phone and event.phone != expect_phone:
        return Classification(
            Verdict.UNKNOWN,
            phone=event.phone,
            reason=(
                f"the buyer was talking about {event.phone}, not {expect_phone}; "
                "nothing here is about this account"
            ),
        )

    by_kind: dict[str, list[Marker]] = {}
    for marker in markers:
        by_kind.setdefault(marker.kind, []).append(marker)

    for kind in KIND_ORDER:
        for marker in by_kind.get(kind, []):
            if marker.matches(text):
                verdict = KIND_VERDICT[kind]
                return Classification(
                    verdict=verdict,
                    matched_marker_id=marker.id,
                    matched_kind=kind,
                    price_cents=event.price_cents if event and verdict is Verdict.SOLD else None,
                    quoted_price_cents=(
                        event.price_cents if event and event.kind is EventKind.RECEIVED else None
                    ),
                    verification_seconds=event.verification_seconds if event else None,
                    phone=event.phone if event else "",
                    reason=f"matched {kind} marker #{marker.id}",
                )

    return Classification(
        Verdict.UNKNOWN,
        price_cents=None,
        quoted_price_cents=event.price_cents
        if event and event.kind is EventKind.RECEIVED
        else None,
        verification_seconds=event.verification_seconds if event else None,
        phone=event.phone if event else "",
        reason="no marker matched",
    )


@dataclass
class DangerReport:
    """What a proposed marker would have done to history.

    Shown before a marker is saved, always. A marker that newly turns past replies into
    `sold` would have signed those accounts out.
    """

    changed: list[dict] = field(default_factory=list)
    newly_destructive: int = 0
    total_checked: int = 0

    @property
    def is_dangerous(self) -> bool:
        return self.newly_destructive > 0


def danger_report(
    transcripts: list[tuple[int, str, Verdict | None]],
    current: list[Marker],
    proposed: list[Marker],
) -> DangerReport:
    report = DangerReport(total_checked=len(transcripts))
    for offer_id, text, _recorded in transcripts:
        before = classify(text, current)
        after = classify(text, proposed)
        if before.verdict is after.verdict:
            continue
        report.changed.append(
            {
                "offer_id": offer_id,
                "before": before.verdict.value,
                "after": after.verdict.value,
                "excerpt": text.strip()[:160],
            }
        )
        if after.is_destructive and not before.is_destructive:
            report.newly_destructive += 1
    return report


#: Markers derived from the buyers' captured wording. They are a starting point that the
#: operator edits — never a hardcoded classifier.
DEFAULT_MARKERS: dict[str, list[dict]] = {
    "tglion": [
        {"kind": "rejected", "pattern": r"\bfreeze\b.*\bno\s*add\b", "is_regex": True},
        {"kind": "sold", "pattern": r"\bcongrats\b.*\badd\b", "is_regex": True},
        {"kind": "country_full", "pattern": "→ full", "is_regex": False},
        # Observed 2026-08-25. The bot answers a number for a country it has stopped buying
        # with this, before asking for anything — so the account was never handed over.
        {"kind": "country_full", "pattern": "this country is full", "is_regex": False},
        # "[⚠️]-Send Password [two-step]" — the account has a cloud password. Ordered above
        # country_full by KIND_ORDER, which is what we want: it stops the run rather than
        # letting a login code be sent into a password prompt, as happened on +491717460714.
        {
            "kind": "needs_2fa",
            "pattern": r"send\s+password\s*\[?\s*two[\s-]*step",
            "is_regex": True,
        },
    ],
    "tg_get2": [
        {"kind": "blocked", "pattern": "active session you haven't logged out", "is_regex": False},
        {"kind": "blocked", "pattern": "cannot verify the account", "is_regex": False},
        {"kind": "failed", "pattern": "capacity for this country is full", "is_regex": False},
        # "Cannot verify the number +…" with no reason given. Ordered *after* the blocked
        # markers by KIND_ORDER, so the active-session case keeps its own verdict — that one
        # is ours to fix and the account survives it; this one is a refusal.
        {"kind": "rejected", "pattern": "cannot verify the number", "is_regex": False},
        {"kind": "sold", "pattern": r"has been verified and .* has been added", "is_regex": True},
    ],
    "newone": [],
    "botstar": [],
}
