"""The mini-app port — what a buyer that sells through a web app can be asked.

**D20** kept NewOne Receiver read-and-assist because its backend was undocumented, and
**[Q13]** was the observation that would lift that. The observation was made on 2026-09-09 and
is written down in `docs/capture/newone-miniapp.md`: the backend, the auth exchange, all
thirty-three endpoints, the order book and the words the buyer uses for a refusal.

This module is the *shape* of that, with no HTTP in it, for the same reason `telegram/gateway.py`
holds no Telethon: the service layer must be testable against an in-memory buyer, and the one
module that dials the network must be replaceable.

**There is still no adapter class per buyer** (**D17**, ARCHITECTURE §6.1). A buyer remains a
row; this is a second *transport* beside `bot_chat`, chosen by the `transport` column, exactly
as the schema has said since the first migration.

Two rules this port exists to keep:

- **Nothing here signs an account out**, the same rule the dialogue interpreter follows.
  Settlement stays outside, behind the confirmation token.
- **A credential is never returned in a value that gets logged.** `init_data` and the tokens
  minted from it are bearer credentials for the operator's own Telegram identity (**T10**).
  They are arguments and fields, never part of a repr that reaches a log line.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from ...domain.errors import AppError

#: The buyer's own names for what a sell session is waiting on next. Read out of its bundle;
#: the app routes on these values, so a run can too.
AWAITING_PHONE_CODE = "phone_code"
AWAITING_PASSWORD = "password"
AWAITING_EMAIL = "email"
AWAITING_EMAIL_CODE = "email_code"

#: ``submit_type`` for **selling an existing account**. The app's other value is ``register``,
#: which is the "create a new account" checkbox — the opposite of what a sale is. Sending
#: ``register`` for a number that already has an account is answered with
#: ``phone_number_occupied`` and the instruction to uncheck the box.
SUBMIT_TYPE_LOGIN = "login"


class MiniAppError(AppError):
    """The buyer's app answered, and the answer was not usable."""

    code = "miniapp.error"
    http_status = 502
    title = "The buyer's app refused"

    def __init__(self, message: str, *, error_code: str = "", **kwargs) -> None:
        super().__init__(message, **kwargs)
        self.error_code = error_code
        """The buyer's own ``error_code``, verbatim.

        Their errors have one envelope — ``{error_code, message, data}`` — and the code is
        the half that is stable. `invalid_access_token`, `phone_number_occupied`,
        `idempotency_key_reused` are theirs; the prose beside them is for a person.
        """


class MiniAppAuthError(MiniAppError):
    """The token, or the `init_data` behind it, is stale.

    Both are short-lived: a token expired inside the observation session, and re-authenticating
    with the *same* `init_data` was refused too, because the blob itself ages out. The caller's
    answer is to mint a fresh one through `requestWebView` — never to retry the old one.
    """

    code = "miniapp.auth_expired"
    retryable = True


@dataclass(frozen=True, slots=True)
class Order:
    """One line of the buyer's own order book — a price, a capacity and the rules together.

    This is the thing the price channel could never be. The channel published 44 countries as
    prose, with no capacity and no requirements; `GET /orders` answers 195 orders over 194
    countries with all three, which is why a mini-app buyer's prices stop coming from posts
    the day this is wired up.
    """

    uuid: str
    country_iso: str
    """Lower-case, this project's convention. The buyer sends ``AF``."""
    country_name: str
    dial_code: str
    """``+93``. Their ``phone_code``."""
    required_prefix: str
    """Their ``require_phone_prefix``, which is **not always the dial code** — Kazakhstan is
    listed under ``+7`` and accepts only ``+77``. Four countries differ today (BM, DO, KZ, VG),
    and a number matched on the country alone would be submitted to a buyer that refuses it —
    and a refusal here deletes the account."""
    price_cents: int
    capacity: int
    """How many more of this country they still want. Never ``None``: every row published one."""
    verification_seconds: int
    """Per country, and **not** the flat 24 h this buyer was seeded with: ``86400``, ``60000``
    and ``120000`` all occur in one reading."""
    high_freeze_risk: bool = False
    """Their own risk flag. This is **[Q15]** — the *Risk control active for this country*
    status the channel showed and we could never read — arriving as a boolean."""
    requires_not_limited: bool = True
    requires_not_old: bool = True
    requires_not_used: bool = True
    """The three rules the sell screen states in words: *accounts with contact limits or synced
    contacts*, *accounts that aren't recently created*, *used or previously sold accounts*."""
    points: float = 0.0
    pinned: bool = False

    @property
    def raw(self) -> str:
        """A one-line human record of where a price came from, for `raw_line`."""
        return (
            f"{self.country_iso.upper()} {self.dial_code} "
            f"${self.price_cents / 100:.2f} capacity {self.capacity}"
        )


@dataclass(frozen=True, slots=True)
class Channel:
    channel_id: int
    url: str
    is_member: bool
    title: str = ""


@dataclass(frozen=True, slots=True)
class Membership:
    """Whether the buyer's door is open at all.

    The app opens on *"Join to continue"* until the seller account has joined the channels
    they require, and on 2026-09-09 it was shut: one of the two was not joined. A run that
    does not read this first would submit a number into a session the buyer has gated.
    """

    is_member: bool
    channels: tuple[Channel, ...] = ()

    @property
    def missing(self) -> tuple[Channel, ...]:
        return tuple(c for c in self.channels if not c.is_member)


@dataclass(frozen=True, slots=True)
class Permissions:
    add_account: bool = False
    register_account: bool = False
    request_payment: bool = False
    invite_user: bool = False
    use_private_config: bool = False


@dataclass(frozen=True, slots=True)
class Limits:
    """What this buyer will pay and how. **[Q2]** for this buyer, from their own `/me`."""

    min_payment_cents: int | None = None
    max_payment_cents: int | None = None
    fee_percentage: float | None = None
    payment_delay_minutes: int | None = None
    email_cooldown_hours: int | None = None
    payment_methods: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Account:
    """Who we are to this buyer, and what they will presently let us do.

    ``permissions.add_account`` is the cheapest pre-flight in the project: one read that says
    whether selling is possible at all, instead of learning it from a refusal that destroys
    the account.
    """

    level: int | None = None
    points: float = 0.0
    joined_at: str = ""
    permissions: Permissions = field(default_factory=Permissions)
    limits: Limits = field(default_factory=Limits)


@dataclass(frozen=True, slots=True)
class Books:
    """The buyer's own count of what we sent and what they paid — **D24**'s independent check.

    Read on 2026-09-09: 12 submitted, 11 accepted, 1 rejected, 91.67%, $11 earned and
    withdrawn, nothing pending. Money is in cents here; the buyer sends decimal strings.
    """

    accounts_total: int = 0
    accepted: int = 0
    rejected: int = 0
    pending: int = 0
    acceptance_rate: float = 0.0
    submitted_today: int = 0
    submitted_this_week: int = 0
    submitted_this_month: int = 0
    open_orders: int = 0
    remaining_capacity: int = 0
    average_approve_delay_seconds: int = 0
    available_balance_cents: int = 0
    pending_balance_cents: int = 0
    income_today_cents: int = 0
    income_this_week_cents: int = 0
    income_this_month_cents: int = 0
    income_all_time_cents: int = 0
    withdrawn_cents: int = 0


@dataclass(frozen=True, slots=True)
class SellSession:
    """One submission the buyer is working through, from `send-code` to the verdict.

    Every verb in the sell flow — `send-code`, `GET /telegram/{id}`, `sign-in`,
    `check-password`, `resend-code` — answers with this same shape, with ``awaiting``
    saying what the buyer wants next: ``phone_code`` · ``password`` · ``email`` ·
    ``email_code``. An **empty** ``awaiting`` is the terminal state: the sign-in
    succeeded and the app shows its *"Your account has been added"* toast.
    """

    session_uuid: str
    awaiting: str = ""
    code_type: str = ""
    """Telegram's own name for the delivery — ``SentCodeTypeSms``, ``SentCodeTypeCall``,
    ``SentCodeTypeFlashCall``, ``SentCodeTypeFragmentSms``, ``SentCodeTypeApp`` …"""
    next_code_type: str | None = None
    code_length: int | None = None
    code_timeout: int | None = None
    session_expires_in: int | None = None
    phone_number: str = ""
    country_code: str = ""
    submit_type: str = ""
    price_cents: int | None = None
    """The quote, sent back with `send-code` — the same fact the chat buyers put in their
    receipts. This is a quote, never the recorded sale price (**B26**)."""
    verification_seconds: int | None = None
    """Per country, and not the flat 24 h this buyer was seeded with."""
    high_freeze_risk: bool = False
    email: str = ""
    email_pattern: str = ""
    email_code_length: int | None = None
    auto_email_available: bool = False
    auto_email_price_cents: int | None = None
    auto_email_timeout_seconds: int | None = None

    @property
    def done(self) -> bool:
        """Empty ``awaiting`` means the buyer has taken the account: the sale is in."""
        return not self.awaiting

    @property
    def wants_code(self) -> bool:
        return self.awaiting == AWAITING_PHONE_CODE

    @property
    def wants_password(self) -> bool:
        return self.awaiting == AWAITING_PASSWORD

    @property
    def wants_email(self) -> bool:
        return self.awaiting in (AWAITING_EMAIL, AWAITING_EMAIL_CODE)


class MiniAppSession(Protocol):
    """One authenticated conversation with a mini-app buyer.

    Opened from a seller account's freshly minted `init_data` and closed after. The first
    four verbs are the reading half, live since 2026-09-09; the sell verbs below are the
    writing half **D20** kept off until the buyer's API was observed. It now is
    (`docs/capture/newone-miniapp.md`), so both halves live behind the same seam.
    """

    async def membership(self) -> Membership:
        """Whether the required channels are joined. Read before believing a sale is possible."""
        ...

    async def account(self) -> Account:
        """Level, permissions and payment limits."""
        ...

    async def orders(self) -> list[Order]:
        """The whole order book, every page.

        Paging is a **cursor**, and the parameter is ``cursor``. ``page`` is accepted and
        silently returns page one for ever, which is how a first attempt at this read 1,500
        rows that were thirty copies of the same fifty.
        """
        ...

    async def books(self) -> Books:
        """Their count of our accounts and our money."""
        ...

    async def send_code(
        self, *, phone_number: str, submit_type: str, idempotency_key: str
    ) -> SellSession:
        """Submit a number. The buyer's backend asks Telegram for a login code.

        ``submit_type`` is ``login`` for selling an existing account — the only value this
        project sends. The buyer enforces **B6** here: the same number sent twice with
        different keys is answered ``idempotency_key_reused``.
        """
        ...

    async def sell_session(self, session_uuid: str) -> SellSession:
        """Poll one submission: ``awaiting``, the code shape, the quote, the deadline."""
        ...

    async def sign_in(
        self,
        session_uuid: str,
        *,
        phone_code: str,
        password: str | None,
        idempotency_key: str,
    ) -> SellSession:
        """Hand over the login code. Empty ``awaiting`` in the reply means the account is in."""
        ...

    async def check_password(
        self, session_uuid: str, *, password: str, idempotency_key: str
    ) -> SellSession:
        """Answer the buyer's `session_password_needed` with the cloud password."""
        ...

    async def resend_code(self, session_uuid: str, *, idempotency_key: str) -> SellSession:
        """Ask the buyer to have Telegram send a fresh code."""
        ...

    async def close(self) -> None: ...


class MiniAppGateway(Protocol):
    async def open(self, *, init_data: str, base_url: str = "") -> MiniAppSession:
        """Exchange a Telegram `init_data` blob for an authenticated session.

        ``init_data`` is a bearer credential and is never stored, logged or defaulted. The
        caller mints it per run from the seller account (`SellerSession.mini_app_init_data`).
        """
        ...
