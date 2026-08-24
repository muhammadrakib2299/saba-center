"""Telegram access, behind one port.

``get_gateway()`` is the single seam. Production returns the Telethon adapter; tests swap
in the in-memory fake, which is how the rules that decide whether a credential is destroyed
can be tested exhaustively without touching a live account.
"""

from __future__ import annotations

from .gateway import (
    AccountCredential,
    AccountSession,
    Identity,
    Message,
    PinnedPeer,
    ProxySpec,
    SafeModeError,
    SellerSession,
    TelegramError,
    TelegramGateway,
    VerifyOutcome,
    VerifyResult,
)

_override: TelegramGateway | None = None


def get_gateway() -> TelegramGateway:
    if _override is not None:
        return _override
    from .telethon_gateway import TelethonGateway

    return TelethonGateway()


def set_gateway(gateway: TelegramGateway | None) -> None:
    """Tests call this. Nothing in the application does."""
    global _override
    _override = gateway


__all__ = [
    "AccountCredential",
    "AccountSession",
    "Identity",
    "Message",
    "PinnedPeer",
    "ProxySpec",
    "SafeModeError",
    "SellerSession",
    "TelegramError",
    "TelegramGateway",
    "VerifyOutcome",
    "VerifyResult",
    "get_gateway",
    "set_gateway",
]
