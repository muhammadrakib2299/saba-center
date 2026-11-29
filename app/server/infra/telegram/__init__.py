"""Telegram access, behind one port.

``get_gateway()`` is the single seam. Production returns the Telethon adapter; tests swap
in the in-memory fake, which is how the rules that decide whether a credential is destroyed
can be tested exhaustively without touching a live account.
"""

from __future__ import annotations

from .gateway import (
    AccountCredential,
    AccountSession,
    AccountSnapshot,
    Authorization,
    DialogMeta,
    Identity,
    LoginOutcome,
    LoginSession,
    LoginStep,
    Message,
    PasswordRemoval,
    PasswordReset,
    PinnedPeer,
    ProxySpec,
    SafeModeError,
    ScrubReport,
    ScrubStep,
    SellerSession,
    SessionTooYoung,
    TelegramError,
    TelegramGateway,
    VerifyOutcome,
    VerifyResult,
    account_frozen,
)

_override: TelegramGateway | None = None
_dev_fake: TelegramGateway | None = None


def get_gateway() -> TelegramGateway:
    if _override is not None:
        return _override

    # Development only: `TGSELL_TELEGRAM_FAKE=true` swaps in the in-memory Telegram so
    # the whole UI — verification, the login-code reader, dry runs — can be driven in a
    # browser against a throwaway data directory without a real account existing. It is
    # never the default, and the health endpoint reports it so a screen can say so.
    from ...config import get_settings

    if get_settings().telegram_fake:
        global _dev_fake
        if _dev_fake is None:
            from .fake import FakeGateway

            _dev_fake = FakeGateway()
        return _dev_fake

    from .telethon_gateway import TelethonGateway

    return TelethonGateway()


def set_gateway(gateway: TelegramGateway | None) -> None:
    """Tests call this. Nothing in the application does."""
    global _override
    _override = gateway


__all__ = [
    "AccountCredential",
    "AccountSession",
    "AccountSnapshot",
    "Authorization",
    "DialogMeta",
    "Identity",
    "LoginOutcome",
    "LoginSession",
    "LoginStep",
    "Message",
    "PasswordRemoval",
    "PasswordReset",
    "PinnedPeer",
    "ProxySpec",
    "SafeModeError",
    "ScrubReport",
    "ScrubStep",
    "SellerSession",
    "SessionTooYoung",
    "TelegramError",
    "TelegramGateway",
    "VerifyOutcome",
    "VerifyResult",
    "account_frozen",
    "get_gateway",
    "set_gateway",
]
