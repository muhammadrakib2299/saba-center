"""Connecting the operator's own Telegram accounts, and what they can reach.

The login code is typed by the operator and used once. It is never stored, never logged and
never written to the database — the backend holds it only for the moment it takes Telegram
to accept it.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...domain.errors import ConflictError, NotFoundError
from ...domain.phones import mask
from ...infra.db import utcnow
from ...infra.models import Buyer, BuyerChannel, SellerAccount
from ...services import buyers as buyers_service
from ...services import sellers as sellers_service
from ..deps import db_session, require_operator
from ..schemas import (
    AddBuyerFromDialogRequest,
    DialogOut,
    SellerCodeRequest,
    SellerLoginOut,
    SellerOut,
    SellerPasswordRequest,
    SellerStartRequest,
)

router = APIRouter(prefix="/sellers", tags=["sellers"])


def _to_out(row: SellerAccount) -> SellerOut:
    return SellerOut(
        phone=row.phone,
        phone_masked=mask(row.phone),
        label=row.label or "",
        username=row.username or "",
        telegram_user_id=row.telegram_user_id,
        authorized=row.authorized,
        active=row.active,
        last_check_at=row.last_check_at,
        created_at=row.created_at,
    )


@router.get("", response_model=list[SellerOut])
def list_sellers(
    session: Session = Depends(db_session), _: str = Depends(require_operator)
) -> list[SellerOut]:
    return [_to_out(row) for row in sellers_service.list_sellers(session)]


@router.post("/login/start", response_model=SellerLoginOut)
async def start(payload: SellerStartRequest, _: str = Depends(require_operator)) -> SellerLoginOut:
    """Ask Telegram to send a login code to that number's own Telegram app."""
    return SellerLoginOut(**await sellers_service.start_login(payload.phone))


@router.post("/login/code", response_model=SellerLoginOut)
async def submit_code(
    payload: SellerCodeRequest, _: str = Depends(require_operator)
) -> SellerLoginOut:
    return SellerLoginOut(**await sellers_service.submit_code(payload.login_id, payload.code))


@router.post("/login/password", response_model=SellerLoginOut)
async def submit_password(
    payload: SellerPasswordRequest, _: str = Depends(require_operator)
) -> SellerLoginOut:
    """Only when the account has a cloud password. Also used once and discarded."""
    return SellerLoginOut(
        **await sellers_service.submit_password(payload.login_id, payload.password)
    )


@router.post("/login/{login_id}/cancel", response_model=dict)
def cancel(login_id: str, _: str = Depends(require_operator)) -> dict:
    sellers_service.cancel_login(login_id)
    return {"cancelled": login_id}


@router.get("/{phone}/dialogs", response_model=list[DialogOut])
async def dialogs(phone: str, _: str = Depends(require_operator)) -> list[DialogOut]:
    """Bots, channels and groups this account can already reach.

    This is how a new buyer is added without hunting for a peer id: the account is already
    in the chat, so the id is already known and can be pinned directly (**B13**).
    """
    return [DialogOut(**row) for row in await sellers_service.list_dialogs(phone)]


@router.post("/{phone}/attach", response_model=dict)
def attach(
    phone: str,
    payload: AddBuyerFromDialogRequest,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> dict:
    """Turn a chat this account is already in into a buyer, or a price channel for one.

    A buyer added this way starts **inactive with live runs off** and no markers: it can be
    dry-run and taught, and it cannot sell anything until someone reviews a transcript.
    """
    seller = session.scalar(select(SellerAccount).where(SellerAccount.phone == phone))
    if seller is None or not seller.authorized:
        raise NotFoundError(f"{phone} is not connected.")

    if payload.kind in ("channel", "group"):
        if not payload.buyer_key:
            raise ConflictError("Say which buyer this channel publishes prices for.")
        buyer = buyers_service.get_buyer(session, payload.buyer_key)
        existing = session.scalar(
            select(BuyerChannel).where(
                BuyerChannel.buyer_id == buyer.id,
                BuyerChannel.channel_peer_id == payload.peer_id,
            )
        )
        if existing is not None:
            return {"status": "already_attached", "buyer": buyer.key, "channel": existing.id}
        channel = BuyerChannel(
            buyer_id=buyer.id,
            channel_peer_id=payload.peer_id,
            title=payload.title[:160],
            invite_or_handle=payload.username or "",
            joined=True,
            active=True,
        )
        session.add(channel)
        session.flush()
        return {"status": "channel_attached", "buyer": buyer.key, "channel": channel.id}

    # A bot becomes a buyer.
    existing = session.scalar(select(Buyer).where(Buyer.peer_id == payload.peer_id))
    if existing is not None:
        return {"status": "already_a_buyer", "buyer": existing.key}

    key = (payload.username or payload.title or f"buyer{payload.peer_id}").lower()
    key = (
        "".join(ch if ch.isalnum() else "_" for ch in key).strip("_")[:40]
        or f"buyer{payload.peer_id}"
    )
    if session.scalar(select(Buyer).where(Buyer.key == key)):
        key = f"{key}_{payload.peer_id % 10000}"

    buyer = Buyer(
        key=key,
        display_name=payload.title or key,
        bot_handle=f"@{payload.username}" if payload.username else "",
        peer_id=payload.peer_id,
        peer_pinned_at=utcnow(),
        commands={
            "start": "/start",
            **({"prices": payload.prices_command} if payload.prices_command else {}),
        },
        active=False,
        live_runs_enabled=False,
        notes="Added from a connected account's chat list. No markers yet: every reply will "
        "classify as unknown until someone teaches it, which is safe and sells nothing.",
    )
    session.add(buyer)
    session.flush()
    return {"status": "buyer_added", "buyer": buyer.key, "peer_id": buyer.peer_id}


@router.delete("/{phone}", response_model=dict)
def disconnect(
    phone: str,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> dict:
    """Forget the account locally. The Telegram session itself is not revoked — signing out
    is reserved for inventory, and doing it to your own account by accident would be a
    bad surprise."""
    sellers_service.disconnect(session, phone)
    return {"disconnected": phone}
