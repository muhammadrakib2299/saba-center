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
from .states import DESTRUCTIVE_VERDICTS, Verdict

#: Evaluation order. Not configurable, not sortable, not a priority column.
#: A buyer's refusal of a number for any reason: *rejected due to spam*, *… contact address
#: restrictions* (2026-11-18), and whatever reason comes next. One pattern, shared by the seed and
#: the migration that teaches an installation seeded before it.
REJECTED_DUE_TO = r"\brejected\s+due\s+to\b"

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
        return self.verdict in DESTRUCTIVE_VERDICTS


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

    if event is not None and event.kind is EventKind.DUPLICATE:
        return Classification(
            verdict=Verdict.DUPLICATE,
            phone=event.phone,
            reason=event.detail or "buyer reported this number as already submitted / duplicate",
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
        # "👎 Number already exists" — 40 times in 4,076 messages.
        # It says the number is spent for this buyer, not that the buyer holds the account.
        {"kind": "duplicate", "pattern": "Number already exists", "is_regex": False},
        {"kind": "duplicate", "pattern": "Number already sent", "is_regex": False},
        {"kind": "duplicate", "pattern": "Number exists", "is_regex": False},
        {"kind": "duplicate", "pattern": "Already sold", "is_regex": False},
        {"kind": "duplicate", "pattern": "Already added", "is_regex": False},
        {"kind": "duplicate", "pattern": "Duplicate number", "is_regex": False},
        {"kind": "rejected", "pattern": r"\bfreeze\b.*\bno\s*add\b", "is_regex": True},
        # Read from both connected accounts' chats on 2026-11-18, each *unknown* until then and
        # its number left held for a person: our code or the number refused before any
        # hand-over (`failed` — 11×, 9×), an account that does not work or was reset
        # (`rejected` — 2×, 1×), and the cloud password refused (`needs_2fa` — 1×).
        {"kind": "failed", "pattern": "Code is incorrect or expired", "is_regex": False},
        {"kind": "failed", "pattern": "Number is incorrect", "is_regex": False},
        {"kind": "rejected", "pattern": "Number is not working", "is_regex": False},
        {"kind": "rejected", "pattern": r"\breset\b.*\bno\s*add\b", "is_regex": True},
        {"kind": "needs_2fa", "pattern": "Password is incorrect", "is_regex": False},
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
        # `country_full`, as BOT - STAR's same sentence and TG-LioN's *this country is full*
        # always were. It shipped as `failed` (the money audit, 2026-11-18), and the verdict is
        # what writes the buyer's *Full* on `country_capacity`: filed `failed`, nothing was
        # written, and the rest of that country in the batch was offered into the same answer,
        # each number spending its one offer to this buyer (**B6**). Migration `d4e7a1c90b35`
        # moves an installation's row while it is still the one this seed wrote.
        {"kind": "country_full", "pattern": "capacity for this country is full", "is_regex": False},
        # "Cannot verify the number +…" with no reason given. Ordered *after* the blocked
        # markers by KIND_ORDER, so the active-session case keeps its own verdict — that one
        # is ours to fix and the account survives it; this one is a refusal.
        {"kind": "rejected", "pattern": "cannot verify the number", "is_regex": False},
        {"kind": "sold", "pattern": r"has been verified and .* has been added", "is_regex": True},
        # The three below were read off 90 days of the operator's own TG GET chat on
        # 2026-09-01 (2,991 messages). Each is a real outcome that classified as `unknown`,
        # which means the offer went to the review queue and a person had to read it.
        #
        # All three are **non-destructive** by KIND_VERDICT, and `danger_report` over the
        # whole transcript confirms it: 172 replies change verdict, 0 become destructive.
        #
        # "⚠️ Error, the entered code is incorrect" — 134 times, the single most common
        # outcome in the file after the receipt. Ours to fix, not a refusal.
        {"kind": "failed", "pattern": "the entered code is incorrect", "is_regex": False},
        # "❕- Sorry, you must cancel two-step verification before adding the account…" — 14
        # times. TG GET wants 2FA **off**, where TG-Lion asks for the password; same verdict
        # either way, because the run must stop rather than improvise (**R2**).
        {"kind": "needs_2fa", "pattern": "cancel two-step verification", "is_regex": False},
        # "⚠️ Number verification expired.. / - Nothing was added to your balance.. /
        # - Reason: Number deleted or withdrawn.." — 24 times. The window closed and no money
        # came: a refusal after the buyer had the account, which is exactly `rejected`. It
        # names the number, so `expect_phone` keeps it from being read as somebody else's.
        {"kind": "rejected", "pattern": "Number verification expired", "is_regex": False},
        # "📵 | Number +447932325217 🇬🇧 rejected due to spam! / 🔓 : TGX0gQ" — the buyer took
        # the number, signed in, and Telegram told it the account is spam-limited. A refusal
        # after the hand-over, sent as an *edit* of the receipt (**D62**). Non-destructive:
        # nothing is ever signed out on it, and settlement refuses a `rejected` verdict.
        {"kind": "rejected", "pattern": "rejected due to spam", "is_regex": False},
        # "🚧 | The number +963…615 🇸🇾 is rejected due to contact address restrictions!" —
        # the same refusal for another reason (a live run, 2026-11-18). Matched nothing, so the
        # account was signed out on a refusal. Any reason is a refusal; migration
        # `f3a9c2d7e1b4` teaches an installation seeded before it.
        {"kind": "rejected", "pattern": REJECTED_DUE_TO, "is_regex": True},
        # Read from both connected accounts' chats on 2026-11-18, each *unknown* until then and
        # its number left held for a person: the number refused before any hand-over (`failed`,
        # back to stock — 61×, 8×, 6×) and a banned number (`rejected` — 2×).
        {"kind": "failed", "pattern": "is not a phone number", "is_regex": False},
        {"kind": "failed", "pattern": "Login timeout", "is_regex": False},
        {"kind": "failed", "pattern": "Invalid number", "is_regex": False},
        {"kind": "rejected", "pattern": "the sent number is banned", "is_regex": False},
        # "📵 | You are banned due to too many incorrect code requests! / Your ban will end
        # in : 2026-08-26 02:08:29 AM" and its softer twin "🖐| Your account has been
        # temporarily banned due to excessive code requests".
        #
        # The costliest thing in the whole transcript. It is not about one account at all —
        # the *seller* is shut out, and every number sent while it lasts is answered the same
        # way. On 2026-08-25 four more numbers went over after the first ban notice, and
        # under **B6** each of those spent that account's one offer to this buyer for
        # nothing. `blocked` is the right verdict (ours to wait out, account untouched), and
        # `run_offers` stops after two in a row so an automated run cannot feed a wall.
        {"kind": "blocked", "pattern": "banned due to too many incorrect code", "is_regex": False},
        {
            "kind": "blocked",
            "pattern": "temporarily banned due to excessive code",
            "is_regex": False,
        },
        # "⚠️ ⚠️ Error, the sent number is already registered !⚠️" — 67 times.
        {"kind": "duplicate", "pattern": "sent number is already registered", "is_regex": False},
        {"kind": "duplicate", "pattern": "number is already registered", "is_regex": False},
        {"kind": "duplicate", "pattern": "Number already exists", "is_regex": False},
        {"kind": "duplicate", "pattern": "Number already sent", "is_regex": False},
        {"kind": "duplicate", "pattern": "Number exists", "is_regex": False},
        {"kind": "duplicate", "pattern": "Already sold", "is_regex": False},
        {"kind": "duplicate", "pattern": "Already added", "is_regex": False},
        {"kind": "duplicate", "pattern": "Duplicate number", "is_regex": False},
    ],
    "newone": [
        {"kind": "duplicate", "pattern": "Number already exists", "is_regex": False},
        {"kind": "duplicate", "pattern": "Number already sent", "is_regex": False},
        {"kind": "duplicate", "pattern": "Number exists", "is_regex": False},
        {"kind": "duplicate", "pattern": "Already sold", "is_regex": False},
        {"kind": "duplicate", "pattern": "Already added", "is_regex": False},
        {"kind": "duplicate", "pattern": "Duplicate number", "is_regex": False},
    ],
    # Read off 1,673 real messages (2026-06-03 → 09-01) and the live chat.
    "botstar": [
        # "⚠️ ⚠️ Error, the number is already registered." (30×)
        {"kind": "duplicate", "pattern": "number is already registered", "is_regex": False},
        {"kind": "duplicate", "pattern": "sent number is already registered", "is_regex": False},
        {"kind": "duplicate", "pattern": "Number already exists", "is_regex": False},
        {"kind": "duplicate", "pattern": "Number already sent", "is_regex": False},
        {"kind": "duplicate", "pattern": "Number exists", "is_regex": False},
        {"kind": "duplicate", "pattern": "Already sold", "is_regex": False},
        {"kind": "duplicate", "pattern": "Already added", "is_regex": False},
        {"kind": "duplicate", "pattern": "Duplicate number", "is_regex": False},
        {"kind": "blocked", "pattern": "you must join the following channel", "is_regex": False},
        # "❕- Sorry, you must cancel two-step verification before adding the account…" (13×).
        {"kind": "needs_2fa", "pattern": "cancel two-step verification", "is_regex": False},
        {
            "kind": "country_full",
            "pattern": "capacity for this country is full",
            "is_regex": False,
        },
        # "- ⚠️ Error, the sent code is incorrect" (10×). Ours to fix, not a refusal.
        {"kind": "failed", "pattern": "the sent code is incorrect", "is_regex": False},
        {"kind": "rejected", "pattern": "is rejected due to spam", "is_regex": False},
        # The same sentence for any other reason (2026-11-18, as TG GET's above).
        {"kind": "rejected", "pattern": REJECTED_DUE_TO, "is_regex": True},
        # Read from the chats on 2026-11-18 (*unknown* until then): a number refused before any
        # hand-over, and a banned one.
        {"kind": "failed", "pattern": "The number is incorrect", "is_regex": False},
        {"kind": "rejected", "pattern": "the sent number is banned", "is_regex": False},
        # The account is already signed out by the time this lands, so it is a loss, not a
        # retry. See `_BOTSTAR_SESSION_GONE` for why this buyer invites it.
        {
            "kind": "rejected",
            "pattern": "cannot be confirmed because the bot session",
            "is_regex": False,
        },
        # "🎉 Congratulations, number +66820937389 confirmed". Anchored on the number so an
        # unprompted confirmation about somebody else's account cannot be read as ours.
        {
            "kind": "sold",
            "pattern": r"congratulations,?\s*(?:the\s+)?number\s*\+?\d{6,15}\s+confirmed",
            "is_regex": True,
        },
    ],
}

# Cheetah's menu is TG-LioN's; ELITE's and SuperReceiver's menus are TG GET's (2026-12-26). No
# sale with any of the three has been seen, so each starts from the wording of the bot it is built
# like: a sentence that differs is *unknown*, which sells nothing and signs nothing out.
DEFAULT_MARKERS["tg_cheetah"] = DEFAULT_MARKERS["tglion"]
DEFAULT_MARKERS["elite_tg"] = DEFAULT_MARKERS["tg_get2"]
DEFAULT_MARKERS["super_receiver"] = DEFAULT_MARKERS["tg_get2"]
