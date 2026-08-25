"""Buyers, and the money they say they owe us."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ...domain.money import format_cents
from ...infra.models import BuyerBalanceRow, Offer, Sale
from ...services import buyers as buyers_service
from ...services import reconciliation
from ...worker import enqueue
from ..deps import db_session, require_operator
from ..schemas import (
    BuyerOut,
    PinPeerRequest,
    ReconcileRequest,
    ReconcileResultOut,
    TaskOut,
)

router = APIRouter(prefix="/buyers", tags=["buyers"])


def _to_out(session: Session, buyer) -> BuyerOut:
    sales = session.execute(
        select(func.count(Sale.id), func.coalesce(func.sum(Sale.price_cents), 0)).where(
            Sale.buyer_id == buyer.id
        )
    ).one()
    offers = session.scalar(select(func.count(Offer.id)).where(Offer.buyer_id == buyer.id)) or 0
    balance = session.scalar(
        select(BuyerBalanceRow)
        .where(BuyerBalanceRow.buyer_id == buyer.id)
        .order_by(BuyerBalanceRow.fetched_at.desc())
    )
    return BuyerOut(
        key=buyer.key,
        display_name=buyer.display_name,
        bot_handle=buyer.bot_handle,
        peer_id=buyer.peer_id,
        peer_pinned_at=buyer.peer_pinned_at,
        transport=str(buyer.transport),
        commands=buyer.commands or {},
        active=buyer.active,
        live_runs_enabled=buyer.live_runs_enabled,
        requires_sign_out=buyer.requires_sign_out,
        requires_2fa_password=buyer.requires_2fa_password,
        supports_automated_settlement=buyer.supports_automated_settlement,
        verification_seconds=buyer.verification_seconds,
        notes=buyer.notes,
        sales_count=int(sales[0] or 0),
        revenue_cents=int(sales[1] or 0),
        revenue_display=format_cents(int(sales[1] or 0)),
        offers_count=offers,
        their_balance_cents=balance.balance_cents if balance else None,
        their_sold_count=balance.sold_count if balance else None,
        their_balance_at=balance.fetched_at if balance else None,
    )


@router.get("", response_model=list[BuyerOut])
def list_buyers(
    active_only: bool = False,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> list[BuyerOut]:
    return [
        _to_out(session, b) for b in buyers_service.list_buyers(session, active_only=active_only)
    ]


@router.get("/{key}", response_model=BuyerOut)
def get_buyer(
    key: str,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> BuyerOut:
    return _to_out(session, buyers_service.get_buyer(session, key))


@router.post("/{key}/pin-peer", response_model=BuyerOut)
def pin_peer(
    key: str,
    payload: PinPeerRequest,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> BuyerOut:
    """Re-pinning is deliberate. A handle resolving elsewhere may be a theft in progress."""
    buyer = buyers_service.pin_peer(session, key, payload.peer_id)
    session.flush()
    return _to_out(session, buyer)


@router.post("/{key}/reconcile", response_model=TaskOut, status_code=202)
def reconcile(
    key: str,
    payload: ReconcileRequest,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> TaskOut:
    """Feed a buyer's own messages in and make our books agree with them.

    In P1 the operator supplies the text; from P2 the seller client reads the same history.
    """
    buyers_service.get_buyer(session, key)  # 404 before a task exists
    task = enqueue(
        session,
        "reconcile_buyer",
        {"buyer": key, "messages": payload.messages, "source": payload.source},
    )
    return TaskOut.model_validate(task)


@router.post("/{key}/reconcile:preview", response_model=ReconcileResultOut)
def reconcile_preview(
    key: str,
    payload: ReconcileRequest,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> ReconcileResultOut:
    """Parse without writing — what *would* change, and what we could not read."""
    from ...domain.buyer_messages import parse_events

    buyers_service.get_buyer(session, key)
    events = parse_events(payload.messages)
    return ReconcileResultOut(
        buyer_key=key,
        messages_read=len(payload.messages),
        events_parsed=len(events),
        sales_recorded=0,
        revenue_cents=sum(e.price_cents or 0 for e in events if e.kind == "sold"),
        accounts_marked_sold=[],
        unknown_to_us=[],
        unreadable=[m[:120] for m in payload.messages if not parse_events([m])][:20],
    )


@router.post("/seed", response_model=list[BuyerOut])
def seed(
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> list[BuyerOut]:
    """Insert the four observed buyers. Existing rows are never overwritten."""
    buyers_service.seed_buyers(session)
    session.flush()
    return [_to_out(session, b) for b in buyers_service.list_buyers(session)]


def reconcile_result_out(report: reconciliation.ReconcileReport) -> ReconcileResultOut:
    return ReconcileResultOut(
        buyer_key=report.buyer_key,
        messages_read=report.messages_read,
        events_parsed=report.events_parsed,
        sales_recorded=report.sales_recorded,
        revenue_cents=report.revenue_cents,
        accounts_marked_sold=report.accounts_marked_sold,
        sales_verified=report.sales_verified,
        unknown_to_us=report.unknown_to_us,
        unreadable=[],
    )
