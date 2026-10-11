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


class AccountDisposition(StrEnum):
    """Why an account was set aside by hand — the *fate* of stock that did not sell.

    Distinct from :class:`Availability`: an account carrying any of these still reads
    ``availability = quarantined`` (out of the sellable pool, its row and its files kept),
    and this says *which* dead end it reached.

    Usually the operator's own verdict, set from the sell-by-hand drawer or a row action when a
    number could not be sold — **and since D69 also Telegram's own.** A refusal at verification
    used to delete the row (**D41**), which left the number visible only as a filename and grew
    a second screen answering the same question as the *Dead* tab beside it. It now lands here,
    as ``dead`` or ``banned``, with Telegram's own sentence in ``notes``: one bucket, one
    vocabulary, one place to look.

    All four are reversible in exactly one way: releasing the account back to ``sellable``
    clears the disposition, the same clearing a hold gets. ``NULL`` is the generic
    hand-withdrawal the *Set aside* tab shows — an account set aside for no stated fate.
    """

    FROZEN = "frozen"
    """Refused as frozen — TG GET's ``❄️ … is frozen by the company``, or Telegram's own
    account freeze. It was never handed over, nothing was paid, and it must never be signed
    out (**buyer_messages.EventKind.FROZEN**).

    Since **D62** it is also where a number the buyer *took and handed back* as spam-limited
    is filed — ``rejected due to spam!`` edited over the buyer's own receipt. The operator's
    *Frozen or banned* button already put spam-blocked stock here by hand; the buyer's word
    now does the same, with a note. That account may already be signed out; the note says."""
    BANNED = "banned"
    """The operator has determined the account is banned, by hand."""
    DEAD = "dead"
    """A revoked or dead session the operator is recording by hand — as opposed to one
    Telegram refused at verification, which leaves no row at all (**D41**)."""
    DELETED = "deleted"
    """The Telegram account itself is gone. Kept here as a labelled record, not removed."""
    WAITING = "waiting"
    """Not gone — *not yet*. A 2FA reset timer that has not expired, an SMS recovery that has
    not landed, a sessions reset still counting down. The sidecars in this stock already say
    so in prose (``twofa_state: reset_pending``, ``sessions_reset_due``), and until now the
    only way to act on that was to set the account aside as though it were dead. It is the
    one fate that is expected to end: the note carries the date, and Release puts it back."""
    DUPLICATE = "duplicate"
    """The same account reached inventory twice, or the number was imported by mistake. Not a
    fault of the account, so it is not ``dead``; kept rather than deleted so the second copy
    is on record instead of quietly vanishing."""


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
    DEAD_SESSION = "dead_session"
    """Telegram refused the session (**D41**). The files are readable — which is what
    separates this from ``BAD_SESSION`` — but the authorisation behind them is gone, so the
    number is not inventory. The pair is kept here with the verdict Telegram gave."""
    BANNED_ACCOUNT = "banned_account"
    """Telegram says the account is banned (**D41**). Kept for the same reason, and apart
    from ``DEAD_SESSION`` because the two mean different things commercially: a revoked
    session may sit on a perfectly good number, a ban does not."""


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
    SESSIONS_ENDED = "sessions_ended"
    """The other devices were signed out of the account, from its own connection, right
    before a hand-over (**D57**). The detail carries how many and which."""
    SCRUBBED = "scrubbed"
    """The account was cleared back to what a fresh signup looks like — photos, last name,
    bio, username, contacts, chats, drafts, block list — and kept signed in. The detail carries
    every step and what it did. Never part of a sale, and never destructive to the credential
    (``services/scrubbing``)."""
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


class Transport(StrEnum):
    BOT_CHAT = "bot_chat"
    MINI_APP = "mini_app"


class Verdict(StrEnum):
    """One reply maps to exactly one of these.

    ``REJECTED`` covers TG-Lion's ``Freeze … No Add`` — a refusal with no payment, absent
    from the inherited audit's vocabulary (**N18**).
    """

    SOLD = "sold"
    DUPLICATE = "duplicate"
    FAILED = "failed"
    REJECTED = "rejected"
    UNKNOWN = "unknown"
    COUNTRY_FULL = "country_full"
    BLOCKED = "blocked"
    NEEDS_2FA = "needs_2fa"
    SKIPPED_ALREADY_TRIED = "skipped_already_tried"
    STOPPED = "stopped"
    REHEARSED = "rehearsed"
    """A dry run reached the end of what a dry run does.

    It is not ``UNKNOWN``. A dry run never submits the number, so no receipt can come and no
    marker can match — reporting "the buyer said something we could not classify" about a
    conversation that was deliberately cut short reads as a failure on every screen, and the
    first real rehearsal against TG-Lion produced exactly that (**§76**). The result of a dry
    run is its *transcript*; this verdict says the rehearsal happened and nothing more."""


#: The only verdicts that may reach the one-way door (**B7**).
#: Duplicate responses are buyer rejections, NEVER destructive verdicts.
DESTRUCTIVE_VERDICTS = frozenset({Verdict.SOLD})


class OfferState(StrEnum):
    QUEUED = "queued"
    PRECHECK = "precheck"
    DIALING = "dialing"
    OFFERED = "offered"
    AWAITING_REPLY = "awaiting_reply"
    REPLIED = "replied"
    CLASSIFIED = "classified"
    SETTLING = "settling"
    SETTLED = "settled"
    NEEDS_ATTENTION = "needs_attention"
    ABORTED = "aborted"


TERMINAL_OFFER_STATES = frozenset(
    {OfferState.SETTLED, OfferState.ABORTED, OfferState.NEEDS_ATTENTION}
)


class OfferStage(StrEnum):
    """Where one offer is **right now**, inside the buyer's own sequence.

    :class:`OfferState` is the coarse lifecycle the ledger keeps (``precheck`` → ``classified``
    → ``settled``); this is the live position *within* it, written as the dialogue walks the
    buyer's script so a watching operator sees the real progression instead of a spinner.

    Every value corresponds to a step a buyer's dialogue actually takes (**BUYERS.md §5**) or an
    event a buyer actually sends (:class:`~..domain.buyer_messages.EventKind`). None is invented
    to make a progress bar look complete — the order below is the order the bots impose, and the
    one the code already follows:

        submit the number → **the buyer asks for the code** → read it from the account → send it
        → *then* the buyer says "Account received"

    That middle step is the whole point. "Account received" is a later answer, not the reply to
    submitting a number, and a run that reads the OTP before the buyer has asked for one hunts
    for something nobody has caused yet (**§77**).
    """

    QUEUED = "queued"
    PREFLIGHT = "preflight"
    """The free checks (**B14**). Nothing has been sent."""
    OPENING = "opening"
    """The buyer's entry command — TG-Lion's ``/sell``. TG GET takes the number with none."""
    AWAITING_PROMPT = "awaiting_prompt"
    """Waiting for the bot to ask for a number (``await kind=prompt``)."""
    SUBMITTING_NUMBER = "submitting_number"
    """``submit_account`` — the number goes over."""
    AWAITING_OTP_REQUEST = "awaiting_otp_request"
    """``await kind=code_requested``. Submitting a number does **not** make Telegram send a
    code; the buyer starting its sign-in does. This is the wait for that."""
    OTP_REQUESTED = "otp_requested"
    """The buyer asked — ``EventKind.CODE_REQUESTED``. The moment the OTP becomes worth reading."""
    READING_CODE = "reading_code"
    """``read_otp`` — listening on the account's own service chat for Telegram's code."""
    CODE_SENT = "code_sent"
    """The code went to the buyer. The value itself is never stored, logged or displayed."""
    AWAITING_RECEIPT = "awaiting_receipt"
    """``await kind=received`` — waiting for the buyer to confirm it holds the account."""
    ACCOUNT_RECEIVED = "account_received"
    """``EventKind.RECEIVED`` — the buyer has it, and has quoted a price."""
    BUYER_PROCESSING = "buyer_processing"
    """``await_final`` — the buyer's own post-receipt work, which differs per buyer: TG GET
    runs an automatic verification timer, TG-Lion a per-country wait."""
    CLASSIFYING = "classifying"
    SIGNING_OUT = "signing_out"
    TAKING_POSSESSION = "taking_possession"
    """Signing the other devices out before the number goes to the buyer (**D57**). Sits
    between pre-flight and the first message; nothing has been handed over yet."""
    """Settlement's one-way door: archive, then the single ``log_out`` (**§6**)."""
    DONE = "done"
    """The run is finished with this account; the verdict and the sale carry it from here."""


#: Stages after which the buyer is holding the number. Reaching one of these means something was
#: handed over, so an interrupted run has to be reconciled rather than simply retried.
HANDED_OVER_STAGES = frozenset(
    {
        OfferStage.CODE_SENT,
        OfferStage.AWAITING_RECEIPT,
        OfferStage.ACCOUNT_RECEIVED,
        OfferStage.BUYER_PROCESSING,
        OfferStage.CLASSIFYING,
        OfferStage.SIGNING_OUT,
    }
)


class RunState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    PAUSED = "paused"
    STOPPING = "stopping"
    STOPPED = "stopped"
    COMPLETED = "completed"
    FAILED = "failed"


class PriceSource(StrEnum):
    CHANNEL = "channel"
    COMMAND = "command"
    MANUAL = "manual"


class Capacity(StrEnum):
    OPEN = "open"
    FULL = "full"
    UNKNOWN = "unknown"


class ConversationScanStatus(StrEnum):
    """The lifecycle of one conversation-classification scan over one account."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ConversationType(StrEnum):
    """What a Telegram conversation is, classified from its entity metadata.

    Classification rules live in the gateway/service layer; this is only the vocabulary.
    """

    PERSON = "person"
    BOT = "bot"
    GROUP = "group"
    SUPERGROUP = "supergroup"
    CHANNEL = "channel"
    UNKNOWN = "unknown"


class SellerRole(StrEnum):
    """What one of the operator's own accounts is used for.

    Several may be connected (**B28**), and connecting a second is only worth something if it
    can take on work the first cannot — read prices, send offers, or both. The default is
    ``both`` because that is what a single connected account has always done.
    """

    PRICES = "prices"
    OFFERS = "offers"
    BOTH = "both"


class SyncRunStatus(StrEnum):
    """The lifecycle of one background synchronisation pass, as recorded in ``sync_runs``."""

    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class UserRole(StrEnum):
    """Who a signed-in person is to this installation.

    Three roles ship; the permission matrix in ``services/permissions.py`` is what each one
    means, and a person may additionally carry named grants beyond their role. The seam
    PRODUCT.md §4 asked for — one dependency, one column — is what this is.
    """

    OWNER = "owner"
    ADMIN = "admin"
    MEMBER = "member"


class LoginStatus(StrEnum):
    """What one sign-in attempt came to. One row per attempt, whatever happened."""

    SUCCESS = "success"
    FAILED = "failed"
    LOCKED = "locked"
    """Refused without checking the password: the identifier or the address is in a
    lockout window. Counted separately from ``failed`` so a brute-force reads as one."""
