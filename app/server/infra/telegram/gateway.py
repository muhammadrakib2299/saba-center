"""The Telegram port.

Everything the rest of the system knows about Telegram is in this file. No service, no
route and nothing in ``domain/`` imports ``telethon`` — only the adapter next door does.
That boundary exists because the client is in maintenance mode and has already moved hosts
once (docs/TECHNOLOGY.md §1), and because the credential is stored in a library-neutral
form so a replacement is an adapter, not a rewrite.

Two client kinds, deliberately separate — the audit conflated them (**C5**):

* **SellerSession** — the operator's own account. Talks to buyers, reads channels.
* **AccountSession** — one piece of inventory. Proves it signs in, reads its own login
  code, and is the only thing that can be signed out.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Protocol, runtime_checkable

from ...domain.errors import AppError


class TelegramError(AppError):
    code = "telegram.error"
    http_status = 502
    title = "Telegram could not be reached"


class SafeModeError(AppError):
    """Raised instead of signing an account out while safe mode is on."""

    code = "telegram.safe_mode"
    http_status = 409
    title = "Safe mode is on"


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


@dataclass(frozen=True, slots=True)
class PinnedPeer:
    """A resolved id, not a handle. Handles are re-registerable after a bot is deleted,
    and this system hands login codes to whatever answers (**B13**, **N1**)."""

    peer_id: int
    handle: str = ""


@dataclass(frozen=True, slots=True)
class Message:
    id: int
    peer_id: int
    text: str
    at: str
    outgoing: bool = False
    buttons: tuple[str, ...] = ()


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

    async def authorizations(self) -> list[str]: ...

    async def log_out(self) -> None:
        """DESTRUCTIVE. Deletes the session file. One call site in the entire codebase."""

    async def close(self) -> None: ...


@runtime_checkable
class SellerSession(Protocol):
    async def send(self, peer: PinnedPeer, text: str) -> Message: ...

    async def history(self, peer: PinnedPeer, limit: int = 100) -> list[Message]: ...

    async def await_reply(
        self, peer: PinnedPeer, after_id: int, timeout_s: int
    ) -> list[Message]: ...

    async def click(self, peer: PinnedPeer, message_id: int, button_label: str) -> Message | None:
        """Press an inline button on a message the bot sent.

        Some buyers (TG-Lion) publish prices and accept accounts through inline
        keyboards rather than commands. ``/list`` first asks *Select price list type:
        Sell | Buy*; ``click`` presses that button and returns the bot's next message —
        the real price list. Returns ``None`` when the button (or the reply) is not
        there, so the caller can fall back without crashing.
        """

    async def resolve(self, handle: str) -> PinnedPeer: ...

    async def close(self) -> None: ...


@runtime_checkable
class TelegramGateway(Protocol):
    async def account_session(self, credential: AccountCredential) -> AccountSession: ...

    async def seller_session(self, phone: str, session_path: Path) -> SellerSession: ...
