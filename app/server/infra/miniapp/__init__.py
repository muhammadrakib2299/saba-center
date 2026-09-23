"""A buyer that sells through a web app, behind one port.

``get_miniapp()`` is the single seam, the same shape ``telegram.get_gateway()`` has: production
returns the HTTP adapter, tests swap in the in-memory buyer. That is what lets the price pass
be tested against a buyer whose order book has an awkward row in it, without dialling anyone.

Only **NewOne Receiver** uses this today (**D20**, **[Q13]**). The transport is a column, not a
class, so a second mini-app buyer costs a row.
"""

from __future__ import annotations

from .gateway import (
    AWAITING_EMAIL,
    AWAITING_EMAIL_CODE,
    AWAITING_PASSWORD,
    AWAITING_PHONE_CODE,
    SUBMIT_TYPE_LOGIN,
    Account,
    Books,
    Channel,
    Limits,
    Membership,
    MiniAppAuthError,
    MiniAppError,
    MiniAppGateway,
    MiniAppSession,
    Order,
    Permissions,
    SellSession,
)

_override: MiniAppGateway | None = None
_dev_fake: MiniAppGateway | None = None


def get_miniapp() -> MiniAppGateway:
    if _override is not None:
        return _override

    # Development only, and the same switch the Telegram fake uses: with
    # `TGSELL_TELEGRAM_FAKE=true` nothing in this process is allowed to reach a real
    # counterparty, and a price pass that quietly dialled the buyer's live API while every
    # other call was faked would be the worst of both.
    #
    # Held, not rebuilt per call: the fake *is* the buyer's state, and a new one each pass
    # would forget every order the developer edited into it.
    from ...config import get_settings

    if get_settings().telegram_fake:
        global _dev_fake
        if _dev_fake is None:
            from .fake import FakeMiniAppGateway

            _dev_fake = FakeMiniAppGateway()
        return _dev_fake

    from .http_gateway import HttpMiniAppGateway

    return HttpMiniAppGateway()


def set_miniapp(gateway: MiniAppGateway | None) -> None:
    """Tests call this. Nothing in the application does."""
    global _override
    _override = gateway


__all__ = [
    "AWAITING_EMAIL",
    "AWAITING_EMAIL_CODE",
    "AWAITING_PASSWORD",
    "AWAITING_PHONE_CODE",
    "SUBMIT_TYPE_LOGIN",
    "Account",
    "Books",
    "Channel",
    "Limits",
    "Membership",
    "MiniAppAuthError",
    "MiniAppError",
    "MiniAppGateway",
    "MiniAppSession",
    "Order",
    "Permissions",
    "SellSession",
    "get_miniapp",
    "set_miniapp",
]
