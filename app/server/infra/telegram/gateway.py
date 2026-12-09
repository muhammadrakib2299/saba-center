"""The Telegram port.

Everything the rest of the system knows about Telegram is in this file. No service, no
route and nothing in ``domain/`` imports ``telethon`` — only the adapter next door does.
That boundary exists because the client is in maintenance mode and has already moved hosts
once (docs/TECHNOLOGY.md §1), and because the credential is stored in a library-neutral
form so a replacement is an adapter, not a rewrite.

Two client kinds, deliberately separate — the audit conflated them (**C5**):

* **SellerSession** — the operator's own account. Talks to buyers, reads channels, and —
  since it is an account like any other — can say who it is, what it looks like and what
  it can reach.
* **AccountSession** — one piece of inventory. Proves it signs in, reads its own login
  code, and is the only thing that can be signed out.

And one more, for the moment between "send me a code" and "here is the code":

* **LoginSession** — a sign-in of one of the operator's own accounts, held open across two
  requests. The code and the cloud password pass through it once and are never kept.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Protocol, runtime_checkable

from ...domain.errors import AppError
from ...domain.sidecar import placeholder_provider


class TelegramError(AppError):
    code = "telegram.error"
    http_status = 502
    title = "Telegram could not be reached"


class FloodWait(TelegramError):
    """Telegram is refusing this account for a stated number of seconds.

    Distinct from ``TelegramError`` because the answer is different: a dropped connection is
    worth retrying now, and a flood wait is worth *not* retrying until it is over. The seconds
    are Telegram's own figure, carried through so the caller can write it down rather than
    discover it again on the next request.
    """

    code = "telegram.flood_wait"
    http_status = 429
    title = "Telegram is asking us to wait"

    def __init__(self, message: str, *, retry_after_s: int, **kwargs) -> None:
        super().__init__(message, **kwargs)
        self.retry_after_s = int(retry_after_s)


class CallTimedOut(TelegramError, TimeoutError):
    """A call on an open connection that Telegram did not answer in time (review **T4**).

    The connect has had a time limit since an exit that accepted TCP and never finished the
    handshake stalled an import. Nothing after it had one, and an exit that stops carrying the
    connection *after* it has opened sends no answer and no error — Telethon reconnects
    through the same exit by itself — so the call waited until the app was restarted, holding
    its task's slot and the account with it.

    Two parents on purpose. A :class:`TelegramError`, so it carries a sentence to every place
    that writes one on a row. And a ``TimeoutError``, so the callers that already catch a
    timeout — a verify's own *"Telegram did not answer"* branch, the reading of a refusal as
    *unreachable* — go on reading it as one. It is never a verdict about the account.
    """

    code = "telegram.timeout"
    http_status = 504
    title = "Telegram did not answer in time"


class SessionEnded(TelegramError):
    """Telegram has ended this session for good, and said so while we were connecting.

    Today that is ``AUTH_KEY_DUPLICATED``: the key was seen in use from two places at once, and
    Telegram revoked it. Distinct from ``TelegramError`` because it is Telegram's answer, not the
    network's — dialling again cannot change it, so nothing should (todo.md §2b).
    """

    code = "telegram.session_ended"
    http_status = 409
    title = "Telegram has ended this session"


class SafeModeError(AppError):
    """Raised instead of signing an account out while safe mode is on."""

    code = "telegram.safe_mode"
    http_status = 409
    title = "Safe mode is on"


class SessionTooYoung(AppError):
    """Telegram refused to end the account's other sessions because ours is under a day old.

    ``FRESH_RESET_AUTHORISATION_FORBIDDEN``: a session may only terminate the others once it
    has been signed in for 24 hours — the same rule that makes a buyer's fresh session say
    *"Please wait 24 hours"*. ``until`` is when it becomes possible, when the adapter could
    work that out from the current session's own creation time.
    """

    code = "telegram.session_too_young"
    http_status = 409
    title = "This session is too new to sign the others out"

    def __init__(self, message: str, *, until: datetime | None = None) -> None:
        super().__init__(message)
        self.until = until


#: What Telegram says when the **account itself** is frozen, as Telethon raises it.
#:
#: There is no typed error for it in Telethon 1.43 — the server's own sentence comes back on a
#: generic error — so the sentence is what this matches on. It is deliberately narrow: three
#: markers, all of which name the freeze rather than the method that tripped over it.
#:
#: It is a **verdict, not a failure**. A frozen account refuses these calls for as long as it is
#: frozen, so asking again is the one thing that cannot help. On the operator's machine that cost
#: **36 dead tasks across two kinds** — 19 `end_other_sessions` and 17 `reset_cloud_password` —
#: and 32 clicks on a button that looked identical after each silent death.
#:
#: Sibling of ``services.possession.session_revoked``, which does the same job for a session
#: Telegram no longer registers.
FROZEN_MARKERS = ("frozen account", "frozen accounts", "frozen_method_invalid")


def account_frozen(exc: BaseException | str) -> bool:
    """Is this Telegram saying *the account is frozen* rather than *the call went wrong*?"""
    name = exc.__class__.__name__ if isinstance(exc, BaseException) else ""
    text = str(exc).lower()
    return name == "FrozenMethodInvalidError" or any(m in text for m in FROZEN_MARKERS)


@dataclass(frozen=True, slots=True)
class PasswordReset:
    """What ``account.resetPassword`` answered.

    ``ok`` — the cloud password is gone. ``wait`` — Telegram started its timer and the reset
    completes at ``until``; ask again then. ``retry`` — a reset was declined or is rate-limited
    and may be asked for again at ``until``.
    """

    state: str
    until: datetime | None = None


@dataclass(frozen=True, slots=True)
class PasswordRemoval:
    """What Telegram answered when removing a cloud password with the held password.

    ``ok`` — the password was removed immediately. ``none`` — Telegram says no cloud password
    was set. ``wrong_password`` — Telegram rejected the password we held (so it cannot be used
    and the account falls back to the seven-day reset). ``retry`` — Telegram asked to wait
    (e.g. a fresh session) until ``until``.
    """

    state: str
    until: datetime | None = None


@dataclass(frozen=True, slots=True)
class Authorization:
    """One signed-in device on an account, as Telegram lists it.

    Nothing secret in it: the device, the app, the address and the two dates are what the
    account's own *Devices* screen shows. ``current`` marks the session this app holds.
    """

    device: str = ""
    app: str = ""
    ip: str = ""
    country: str = ""
    created_at: datetime | None = None
    active_at: datetime | None = None
    current: bool = False

    @property
    def label(self) -> str:
        return f"{self.device} / {self.app} / {self.ip}"

    def as_dict(self) -> dict:
        return {
            "device": self.device,
            "app": self.app,
            "ip": self.ip,
            "country": self.country,
            "created_at": iso_utc(self.created_at),
            "active_at": iso_utc(self.active_at),
        }


class VerifyOutcome(StrEnum):
    ALIVE = "alive"
    DEAD = "dead"
    BANNED = "banned"
    NEEDS_2FA = "needs_2fa"
    UNREACHABLE = "unreachable"
    """A network or proxy failure. Never demotes an account — a proxy outage is not death."""


@dataclass(frozen=True, slots=True)
class Identity:
    user_id: int
    first_name: str = ""
    last_name: str = ""
    username: str = ""
    phone: str = ""

    # Telegram returns these on the same `get_me()` the health check already makes, and they
    # were being thrown away. They matter more than anything else here: a valid auth key
    # proves the *session* works, not that the **number still receives a login code** — and a
    # login code is the entire product. A restricted or deleted account answers `whoami`
    # perfectly and cannot be sold, which is exactly the "alive but nobody can sign in"
    # inventory an operator ends up holding.
    deleted: bool = False
    restricted: bool = False
    restriction_reason: str = ""
    scam: bool = False
    fake: bool = False

    @property
    def unsellable_reason(self) -> str:
        """Why Telegram itself would stop this number completing a sale, or ``""``."""
        if self.deleted:
            return "the account has been deleted"
        if self.scam:
            return "Telegram has flagged the account as a scam"
        if self.fake:
            return "Telegram has flagged the account as fake"
        if self.restricted:
            return f"Telegram has restricted the account: {self.restriction_reason}".rstrip(": ")
        return ""

    @property
    def display_name(self) -> str:
        return " ".join(part for part in (self.first_name, self.last_name) if part)


@dataclass(frozen=True, slots=True)
class ServiceChatState:
    """What Telegram's own service chat (777000) holds for this account, right now.

    Read when no code was found, so the miss can say *why*. The cases need different responses
    from the operator and used to be one silent "nothing came":

    * :attr:`unreadable` — **the read itself failed**. Nothing is known about this chat, and in
      particular *nothing arrived* is not known. Its own state since §241's review: it was
      folded into "``newest_age_s is None``" together with *empty*, and the caller that ends a
      run early on silence therefore ended it on a dropped socket. These accounts dial through
      a residential SOCKS5 exit and the 2026-09-02 condition — the DC reset mid-read — is
      exactly how the read fails.
    * ``newest_age_s is None`` and not unreadable — the service chat is **empty**. Telegram has
      never written to this account. A login code was not delivered here.
    * a code, older than the freshness window — it **was** delivered, we called it stale. The
      operator can still try it; only they know when the buyer asked.
    * no code, but recent traffic — Telegram is talking to this account and is not sending
      login codes to it, which points at SMS delivery rather than at us.
    """

    newest_age_s: int | None = None
    """Age of the newest message in the service chat, in seconds. ``None`` when there is none
    **or when the chat could not be read** — :attr:`unreadable` is what tells those apart."""
    code_age_s: int | None = None
    """Age of the newest message that *looks like* a login code, if any."""
    messages_seen: int = 0
    unreadable: bool = False
    """Did the read fail? A gateway swallows what ``get_messages`` throws — a fresh account has
    no such chat, and one unreachable read must not abort a verification — so the failure has
    to arrive as a value or it arrives as a silence. **Nothing below may be read as evidence
    when this is true.**"""
    error: str = ""
    """What went wrong, for the row and the log. Never a credential."""


@dataclass(slots=True)
class ScrubStep:
    """One clearing step and what became of it.

    A scrub is a dozen unrelated Telegram calls across several layers, and one of them being
    unavailable in this Telethon build — or refused for this account — must not abandon the
    other eleven half way. So each step reports for itself, and the report names what ran.
    """

    name: str
    ok: bool
    detail: str = ""

    def as_dict(self) -> dict:
        return {"name": self.name, "ok": self.ok, "detail": self.detail}


@dataclass(slots=True)
class ScrubReport:
    """What a *clear all data* pass did, step by step.

    ``still_signed_in`` is the promise of the whole operation: clearing an account is not
    signing it out, and nothing in the scrub may call ``log_out``. It is asserted at the end
    rather than assumed, because a scrub that quietly revoked the credential would be
    discovered days later by a buyer refusing to pay.
    """

    steps: list[ScrubStep] = field(default_factory=list)
    still_signed_in: bool = False
    photos_deleted: int = 0
    contacts_removed: int = 0
    chats_cleared: int = 0
    chats_left: int = 0
    unblocked: int = 0
    sessions_ended: int = 0
    sessions_too_young_until: datetime | None = None
    """Set when Telegram refused the authorisation reset because our session is under a day
    old. Not a failure of the clear — the rest ran (**D57**'s own rule, same wording)."""

    @property
    def ok(self) -> bool:
        """Every step that ran, ran. A refused authorisation reset is reported, not fatal."""
        return self.still_signed_in and all(step.ok for step in self.steps)

    @property
    def failed(self) -> list[str]:
        return [step.name for step in self.steps if not step.ok]

    def as_dict(self) -> dict:
        return {
            "steps": [step.as_dict() for step in self.steps],
            "still_signed_in": self.still_signed_in,
            "photos_deleted": self.photos_deleted,
            "contacts_removed": self.contacts_removed,
            "chats_cleared": self.chats_cleared,
            "chats_left": self.chats_left,
            "unblocked": self.unblocked,
            "sessions_ended": self.sessions_ended,
            "sessions_too_young_until": iso_utc(self.sessions_too_young_until),
            "ok": self.ok,
            "failed": self.failed,
        }


@dataclass(frozen=True, slots=True)
class VerifyResult:
    outcome: VerifyOutcome
    identity: Identity | None = None
    detail: str = ""
    retry_after_s: int | None = None
    """Set on flood waits so the worker reschedules rather than hammering."""


@dataclass(frozen=True, slots=True)
class ProxySpec:
    kind: str
    host: str
    port: int
    username: str | None = None
    password: str | None = None
    rdns: bool = True


@dataclass(frozen=True, slots=True)
class AccountCredential:
    """Everything needed to dial as one account. Assembled by the service layer so the
    adapter never touches the database or the secret box."""

    phone: str
    session_path: Path
    api_id: int
    api_hash: str
    device_fingerprint: dict = field(default_factory=dict)
    proxy: ProxySpec | None = None


def refuse_placeholder(credential: AccountCredential) -> None:
    """A provider's password placeholder is never dialled (``bugs.md``, 2026-11-18).

    ``verification.build_credential`` refuses to build such a credential — the placeholder is
    filled in from the proxy account connected here, or refused (``proxies.resolve_password``).
    This is the second lock, in both adapters, for any path that builds a credential by hand: the
    provider answers a placeholder with a failed login, from this machine's address, every time.
    """
    refuse_placeholder_exit(credential.proxy, whose=f"{credential.phone}'s exit")


def refuse_placeholder_exit(proxy: ProxySpec | None, *, whose: str = "this exit") -> None:
    """The same lock, for an exit asked about on its own (``exit_carries_telegram``)."""
    provider = placeholder_provider(proxy.password if proxy is not None else None)
    if provider is not None:
        raise TelegramError(
            f"{whose} still carries {provider}'s password placeholder; refusing to send it to "
            "the provider"
        )


#: The answers to *does this exit carry Telegram?* that are the exit's miss: nothing Telegram said
#: came back through it. ``auth_failed`` is the provider's door refusing the login.
EXIT_MISSES = frozenset(
    {"closed", "web_page", "reset", "refused", "unreachable", "timed_out", "auth_failed"}
)


@dataclass(frozen=True, slots=True)
class ExitCheck:
    """Whether an exit carries Telegram for one account (``TelegramGateway.exit_carries_telegram``).

    ``ok`` is Telegram's ``res_pq`` back through the exit. Otherwise ``code`` says why not — one
    of :data:`EXIT_MISSES`, each the exit's miss, or ``unreadable`` (the account's session does not
    say where its data centre is, so nothing was asked) or ``unknown`` (the check could not
    finish, for no reason that is the exit's). ``detail`` is what was asked and what came back,
    in words: *"Telegram's data centre 4 answered through the exit in 412 ms"*.
    """

    ok: bool
    code: str
    detail: str
    dc_id: int | None = None
    ms: int = 0

    @property
    def exits_miss(self) -> bool:
        """The exit did not carry Telegram — the miss a fresh exit can mend."""
        return not self.ok and self.code in EXIT_MISSES


@dataclass(frozen=True, slots=True)
class PinnedPeer:
    """A resolved id, not a handle. Handles are re-registerable after a bot is deleted,
    and this system hands login codes to whatever answers (**B13**, **N1**)."""

    peer_id: int
    handle: str = ""
    kind: str = ""
    """``channel`` · ``supergroup`` · ``group`` · ``bot``/``person``, or empty for "unknown".

    The id alone is ambiguous, and Telethon resolves a bare integer as a **user**: reading a
    price channel by its unmarked id therefore asked Telegram for `PeerUser(user_id=…)`, which
    the account's session cache can only answer if some earlier call happened to have cached
    that id. When it had not, the sync failed with Telethon's own
    *"Could not find the input entity"* — the operator seeing a library docs URL on the Prices
    page.

    ``read()`` had this right from the start (`_peer_for(kind, peer_id)`); ``history()`` did
    not, and the two paths disagreed about the same peer. Empty keeps the old behaviour, so a
    caller that genuinely does not know the kind is unchanged.
    """


@dataclass(frozen=True, slots=True)
class Message:
    id: int
    peer_id: int
    text: str
    at: str
    outgoing: bool = False
    buttons: tuple[str, ...] = ()


def iso_utc(value: datetime | None) -> str | None:
    """A timestamp in the one shape the database and the API already use: UTC, millisecond
    precision, ``Z``. A naive datetime is taken as UTC — Telethon's are aware."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


@dataclass(frozen=True, slots=True)
class DialogDetails:
    """Everything else Telegram says about a conversation on the same dialog read — who it
    is, its standing, its shape, and the dialog's own state.

    Still metadata. Every field is a name, a flag, a count or a date that Telegram attaches
    to the *chat*; none of it is what anyone said in it. Kept apart from :class:`DialogMeta`
    so the classifier's input stays the handful of booleans it needs, and so a scan that
    keeps details keeps one record rather than thirty columns. Every field is defaulted: an
    adapter that cannot say does not guess.
    """

    # -- who: people and bots
    first_name: str = ""
    last_name: str = ""
    phone: str = ""
    """Only when Telegram shows it to this account — a contact, or a number made public."""
    is_contact: bool = False
    is_mutual_contact: bool = False
    is_premium: bool = False
    is_deleted: bool = False
    is_support: bool = False
    last_seen: str = ""
    """``online`` · ``recently`` · ``within_week`` · ``within_month`` · the ISO-8601 moment
    they were last online · ``""`` when hidden, or not a person."""

    # -- standing: everyone
    scam: bool = False
    fake: bool = False
    restricted: bool = False
    restriction_reason: str = ""
    has_photo: bool = False

    # -- shape: groups and channels
    chat_kind: str = ""
    """``basic`` · ``supergroup`` · ``forum`` · ``gigagroup`` · ``broadcast``; empty for a
    person or a bot."""
    is_creator: bool = False
    is_admin: bool = False
    has_left: bool = False
    joined_at: datetime | None = None
    """When this account joined — or, for a chat it created, when that was."""
    has_linked_chat: bool = False
    protected_content: bool = False
    slow_mode: bool = False
    is_deactivated: bool = False

    # -- the dialog itself
    mute_until: datetime | None = None
    """Telegram says *forever* with a date at the end of 32-bit time (2038)."""
    unread_mentions: int | None = None
    unread_reactions: int | None = None
    last_message_id: int | None = None
    last_message_outgoing: bool | None = None
    """Whether the newest message is this account's own. A direction, never a text."""
    has_draft: bool = False

    def as_dict(self) -> dict:
        """What the scan stores: the same keys, dates as ISO-8601 text, nothing else changed."""
        out: dict = {}
        for spec in fields(self):
            value = getattr(self, spec.name)
            out[spec.name] = iso_utc(value) if isinstance(value, datetime) else value
        return out


@dataclass(frozen=True, slots=True)
class DialogMeta:
    """One conversation's classification-relevant metadata, adapter-neutral.

    The service layer classifies from these booleans; it never sees a Telethon object.
    ``title`` and ``username`` are the only identity-ish text kept — no message content.
    """

    peer_id: int | None
    """Telegram peer id when one exists. ``None`` for unsupported/ambiguous entities."""
    is_user: bool = False
    is_bot: bool = False
    is_group: bool = False
    """A basic group — not a supergroup."""
    is_supergroup: bool = False
    is_channel: bool = False
    """A broadcast channel — not a supergroup."""
    title: str = ""
    username: str = ""
    is_archived: bool = False
    is_pinned: bool = False
    last_activity_at: datetime | None = None
    participants: int | None = None
    """Member count, when Telegram reports one. Still metadata, never content."""
    verified: bool = False
    """Telegram's own verified badge on the entity."""
    unread_count: int | None = None
    """Unread messages in this chat at scan time. A number, not what they say."""
    details: DialogDetails = field(default_factory=DialogDetails)
    """The rest of what the same read said about the chat — see :class:`DialogDetails`."""


@dataclass(frozen=True, slots=True)
class ChatMessage:
    """One message, read live from Telegram for a person to look at.

    This is the one place message content crosses the port, and it is deliberately not a
    model: nothing here is ever written to the database. The read is on request, the
    result goes to the browser, and the row that pointed at the chat stays as it was.
    """

    id: int
    at: str
    outgoing: bool = False
    sender: str = ""
    """Who sent it, for a group or channel. Empty for the account's own messages."""
    text: str = ""
    media: str = ""
    """`photo` · `video` · `video_note` · `voice` · `audio` · `sticker` · `file` · `contact`
    · `location` · `poll` · `other`, or empty for a plain text message."""
    media_label: str = ""
    """A file name, a sticker's emoji, a poll's question — the short thing to show."""
    service: bool = False
    """A system line — someone joined, a message was pinned — rather than a message."""
    reply_to: int | None = None
    edited: bool = False


@dataclass(frozen=True, slots=True)
class AccountSnapshot:
    """What the account looks like from the inside, taken while it is already connected.

    An account is not just a phone number that signs in: a buyer's price depends on how
    *used* it looks, and an operator deciding what to sell wants to see the face and the
    chat counts without opening Telegram. Every field is optional — a snapshot is a
    courtesy, and a failure to take one must never change a verification's verdict.
    """

    photo: bytes | None = None
    """The profile photo as JPEG bytes. ``None`` means the account has none."""
    dialogs: dict[str, int] = field(default_factory=dict)
    """``private`` · ``bots`` · ``groups`` · ``channels`` · ``archived`` · ``unread`` ·
    ``total``. Empty means the scan did not run, which is different from an account with
    no chats at all — that one reports zeroes."""
    scanned: bool = False
    """Whether the dialog scan completed. Separates "no chats" from "did not look"."""


class LoginOutcome(StrEnum):
    """What one step of a sign-in came back with. Telegram's exceptions are mapped to these
    at the adapter, so the service never handles a Telethon error type."""

    CODE_SENT = "code_sent"
    SIGNED_IN = "signed_in"
    PASSWORD_NEEDED = "password_needed"
    QR_PENDING = "qr_pending"
    QR_EXPIRED = "qr_expired"
    CODE_INVALID = "code_invalid"
    CODE_EXPIRED = "code_expired"
    PASSWORD_INVALID = "password_invalid"
    PHONE_INVALID = "phone_invalid"
    FLOOD_WAIT = "flood_wait"
    REFUSED = "refused"
    """Anything else Telegram said no to; ``detail`` carries its words."""


@dataclass(frozen=True, slots=True)
class LoginStep:
    outcome: LoginOutcome
    detail: str = ""
    retry_after_s: int | None = None
    hint: str = ""
    """The cloud-password hint, on ``PASSWORD_NEEDED``. Never the password."""
    code_via: str | None = None
    """How Telegram delivered the code: ``app`` · ``sms`` · ``call`` · ``flash_call`` ·
    ``missed_call`` · ``email`` · ``email_setup_required`` · ``fragment`` · ``firebase`` ·
    ``other``."""
    code_length: int | None = None
    resend_after_s: int | None = None
    next_code_via: str | None = None
    delivery_detail: str = ""


@runtime_checkable
class AccountSession(Protocol):
    async def whoami(self) -> VerifyResult:
        """The proof-of-login check. Opening the file is not proof (**B3**)."""

    async def snapshot(self) -> AccountSnapshot:
        """The photo and the chat counts. Read-only, and never raises."""
        ...

    async def dialogs(self, limit: int = 500) -> list[DialogMeta]:
        """Iterate this account's conversations as adapter-neutral metadata.

        Read-only. May raise on live-network failure — the caller decides whether a scan
        fails or records what it got.
        """

    async def wait_for_login_code(self, timeout_s: int) -> str | None: ...

    async def recent_login_code(self, max_age_s: int) -> str | None:
        """A code that arrived *before* anyone started listening.

        A buyer that signs in the moment the number is pasted has already triggered the
        code by the time the operator clicks "get code"; waiting for a *new* message would
        then wait forever. Read the service chat first, listen second.
        """
        ...

    async def service_chat_state(self) -> ServiceChatState:
        """What the account's own Telegram actually holds, whether or not it holds a code.

        A miss used to be silent: the reader returned "nothing came" and the operator had no
        way to tell *Telegram sent the code somewhere we cannot read* from *the code is sitting
        right there and we called it stale*. Those need opposite responses, so the difference
        has to be on screen.
        """
        ...

    async def authorizations(self) -> list[str]: ...

    async def sessions(self) -> list[Authorization]:
        """Every signed-in device, ours included (``current``). ``authorizations()`` is the
        older, label-only view of the same list without ours."""
        ...

    async def end_other_sessions(self) -> int:
        """DESTRUCTIVE for everyone but us: terminate every other device's session and say how
        many there were. Telegram refuses it from a session under a day old
        (:class:`SessionTooYoung`). Called before a hand-over and never after one (**D57**):
        after the receipt the buyer's own login is one of the "others"."""
        ...

    async def has_cloud_password(self) -> bool | None:
        """Whether a cloud (two-step) password stands on the account — Telegram's own answer,
        which outranks the sidecar. ``None`` when it would not say."""
        ...

    async def reset_cloud_password(self) -> PasswordReset:
        """Ask Telegram to remove the cloud password (``account.resetPassword``). The first
        call starts a seven-day timer; a call after ``until`` completes it. Never destructive
        to the credential; the session stays signed in throughout (**D59**)."""
        ...

    async def cancel_cloud_password_reset(self) -> None:
        """Withdraw a pending reset (``account.declinePasswordReset``)."""
        ...

    async def remove_cloud_password(self, current: str) -> PasswordRemoval:
        """Remove a standing cloud password immediately using the held password ``current``
        (``account.updatePasswordSettings`` with an empty new hash). Never logs ``current``."""
        ...

    async def scrub(self) -> ScrubReport:
        """Strip the account back to what a fresh signup looks like, and KEEP it signed in.

        Photos, last name, bio, username, contacts, drafts, chat history, the block list and
        every other device — gone. The first name stays, because Telegram refuses an empty one
        and inventing a replacement is not what *clear all data* says it does; and 2FA stays,
        because removing a cloud password needs the password (**R2**).

        DESTRUCTIVE **on Telegram** and irreversible there, and deliberately not destructive
        here: nothing in this method may call ``log_out``, and the report says whether the
        account is still authorised when it returns.
        """
        ...

    async def log_out(self) -> None:
        """DESTRUCTIVE. Deletes the session file. One call site in the entire codebase."""

    async def close(self) -> None: ...


@runtime_checkable
class SellerSession(Protocol):
    async def approve_login(self, token: bytes) -> None:
        """Approve another device's QR sign-in to this account (``auth.acceptLoginToken``), as
        *Settings → Devices → Link Desktop Device* does on a phone (D259). Raises
        :class:`TelegramError` when the token is expired, invalid or already used."""

    async def whoami(self) -> VerifyResult:
        """Is this account still signed in, and as whom. The 15-minute health check is
        exactly this call and nothing more."""

    async def snapshot(self, *, chats: bool = True) -> AccountSnapshot:
        """The photo and the chat counts. Read-only, and never raises.

        ``chats=False`` takes the photo alone. The counts are a walk of up to 500 chats, the
        call Telegram is quickest to answer with a flood wait, and a first sync's scan walks
        them a moment later and writes the same counts (the setup review's S10).
        """
        ...

    async def dialogs(self, limit: int = 500) -> list[DialogMeta]:
        """This account's conversations as metadata — the conversation scan's input."""

    async def read(
        self,
        peer_id: int,
        kind: str,
        *,
        limit: int = 50,
        before_id: int | None = None,
        query: str = "",
        handle: str = "",
    ) -> list[ChatMessage]:
        """The newest ``limit`` messages of one chat, newest first, for a person to read.

        ``kind`` is the scan's own classification (``person`` · ``bot`` · ``group`` ·
        ``supergroup`` · ``channel``): the scan stores Telegram's *unmarked* entity id, which
        on its own does not say whether it names a user or a channel. ``before_id`` pages
        older; ``query`` is Telegram's own search. Read-only, and nothing is stored.
        """
        ...

    async def send(self, peer: PinnedPeer, text: str) -> Message: ...

    async def send_chat_message(
        self,
        peer_id: int,
        kind: str,
        *,
        text: str = "",
        file_bytes: bytes | None = None,
        file_name: str | None = None,
        handle: str = "",
        reply_to: int | None = None,
    ) -> ChatMessage:
        """Send text, or a file with a caption, into one chat — the conversation drawer's
        composer. The same ``peer_id``/``kind``/``handle`` triple :meth:`read` takes. It was
        only ever on the Telethon session, so the fake gateway answered the composer with an
        ``AttributeError`` and the drawer with a 500."""
        ...

    async def history(
        self,
        peer: PinnedPeer,
        limit: int = 100,
        since: datetime | None = None,
        after_id: int | None = None,
    ) -> list[Message]:
        """The newest ``limit`` messages in a chat, oldest first.

        ``since`` bounds the read by time rather than by count: a price channel that posts
        sixty times a day is read as *the last three days*, not *the last forty posts*.
        ``after_id`` bounds it by message id — only what came after a message already on
        record — which is what makes a five-minute top-up one request rather than five
        pages of a chat the record already holds (**D63**).
        """
        ...

    async def await_reply(
        self, peer: PinnedPeer, after_id: int, timeout_s: int, *, quiet_s: float | None = None
    ) -> list[Message]:
        """Wait for what the buyer says next, as one or more messages.

        With ``quiet_s`` unset the first message ends the wait — the sale path, where that first
        message (or its edit) *is* the answer. With ``quiet_s`` set the wait keeps collecting
        until the bot has been quiet for that long, bounded by ``timeout_s``: a price list can
        span several messages (one near Telegram's 4,096-character cap, then the remainder), and
        returning on the first would read half a list and delist the rest (**review P1**).
        """
        ...

    async def click(self, peer: PinnedPeer, message_id: int, button_label: str) -> Message | None:
        """Press an inline button on a message the bot sent.

        Some buyers (TG-Lion) publish prices and accept accounts through inline
        keyboards rather than commands. ``/list`` first asks *Select price list type:
        Sell | Buy*; ``click`` presses that button and returns the bot's next message —
        the real price list. Returns ``None`` when the button (or the reply) is not
        there, so the caller can fall back without crashing.
        """

    async def mini_app_init_data(self, peer: PinnedPeer) -> str:
        """Open a buyer's mini app and return Telegram's signed launch blob for it.

        A mini-app buyer has no chat to script (**D20**): its selling happens over its own
        HTTP backend, and what authenticates us there is this blob. Telegram mints it, the
        buyer verifies the signature, and no browser is involved anywhere (TECHNOLOGY §2).

        **The result is a bearer credential** and is short-lived. It is minted per pass,
        handed straight to the mini-app port, and never stored or logged (**T10**).
        """
        ...

    async def resolve(self, handle: str) -> PinnedPeer: ...

    async def close(self) -> None: ...


@runtime_checkable
class LoginSession(Protocol):
    """A sign-in of one of the operator's own accounts, held open between two requests.

    The service keeps the object in memory for the minutes it takes a person to read a
    code off their phone. Nothing typed into it is stored anywhere by the adapter either.
    """

    async def is_authorized(self) -> bool:
        """Whether the session file on disk already signs in — no code needed."""
        ...

    async def request_code(self) -> LoginStep:
        """``CODE_SENT``, ``SIGNED_IN``, or why not (``PHONE_INVALID``, ``FLOOD_WAIT``, ``REFUSED``)."""
        ...

    async def resend_code(self) -> LoginStep:
        """Ask Telegram for the next delivery channel (``auth.resendCode``)."""
        ...

    async def submit_code(self, code: str) -> LoginStep:
        """``SIGNED_IN`` · ``PASSWORD_NEEDED`` · ``CODE_INVALID`` · ``CODE_EXPIRED`` ·
        ``REFUSED``."""
        ...

    async def submit_password(self, password: str) -> LoginStep:
        """``SIGNED_IN`` · ``PASSWORD_INVALID`` · ``REFUSED``."""
        ...

    async def whoami(self) -> VerifyResult:
        """After ``SIGNED_IN``: the identity to persist."""
        ...

    async def dialogs(self, limit: int = 500) -> list[DialogMeta]: ...

    async def close(self) -> None: ...


@runtime_checkable
class QrLoginSession(Protocol):
    """Official ``auth.exportLoginToken`` QR sign-in for the operator's own account (D206)."""

    @property
    def qr_url(self) -> str: ...

    @property
    def expires_in_s(self) -> int: ...

    async def poll(self) -> LoginStep:
        """``QR_PENDING`` · ``QR_EXPIRED`` · ``PASSWORD_NEEDED`` · ``SIGNED_IN`` ·
        ``FLOOD_WAIT`` · ``REFUSED``."""
        ...

    async def submit_password(self, password: str) -> LoginStep:
        """``SIGNED_IN`` · ``PASSWORD_INVALID`` · ``REFUSED``."""
        ...

    async def whoami(self) -> VerifyResult: ...

    async def dialogs(self, limit: int = 500) -> list[DialogMeta]: ...

    async def close(self) -> None: ...


@runtime_checkable
class TelegramGateway(Protocol):
    async def account_session(
        self, credential: AccountCredential, *, redial: bool = True
    ) -> AccountSession:
        """Open a stock account's own connection, through its own exit.

        ``redial`` is whether the connection may be dialled again *by itself* when it drops.
        Left on, it is the library's own behaviour and what every dial had until 2026-11-18. A
        verification turns it off: a redial that connects is neither counted nor paused for,
        so an exit that accepts a connection and closes it again was dialled about three times
        a second for the whole of the verification's wait — 1,169 times in the twenty-eight
        minutes of the first real import on the operator's PC (review **T5**, measured). Off, a
        drop ends the call at once with what the far end did, and the caller decides.
        """
        ...

    async def seller_session(self, phone: str, session_path: Path) -> SellerSession: ...

    async def login_session(self, phone: str, session_path: Path) -> LoginSession:
        """Open (or create) the seller session file at ``session_path`` for a sign-in."""
        ...

    async def qr_login_session(self, session_path: Path) -> QrLoginSession:
        """Open a temporary seller session file and start an official Telegram QR login."""
        ...

    async def exit_carries_telegram(
        self, session_path: Path, proxy: ProxySpec, *, timeout_s: float
    ) -> ExitCheck:
        """Does ``proxy`` carry Telegram for the account whose session is at ``session_path``?

        Asked the way the account uses the exit, and **without its key**: one unencrypted
        ``req_pq_multi`` to the account's own data centre — the address and data centre its
        session names, the ones its dial uses — through the exit, answered with ``res_pq``. The
        first message of any sign-in (``authenticator.do_authentication``), signed by nothing.

        *Fresh exit* asked ``proxies.probe`` instead: a TCP connect to ``api.telegram.org``, the
        Bot API's web front, which an exit can reach while it closes every connection to a data
        centre — two accounts on the operator's PC were kept on such exits and missed every
        verification (``bugs.md``, 2026-11-18). Every miss is answered, never raised.
        """
        ...
