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
    BuyerPatch,
    PinPeerRequest,
    ReconcileRequest,
    ReconcileResultOut,
    TaskOut,
)

router = APIRouter(prefix="/buyers", tags=["buyers"])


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


@router.patch("/{key}", response_model=BuyerOut)
def patch_buyer(
    key: str,
    payload: BuyerPatch,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> BuyerOut:
    """Change what the operator is allowed to change about a buyer.

    ``live_runs_enabled`` is the one that mattered: :func:`buyers.set_live_runs` existed and
    no route called it, while every other write set the flag to ``False`` (the seed, a
    marker edit, attaching a buyer from a dialog). It could only ever go False → False, so
    an automated live run was unreachable through the product — the gate had no handle, and
    the Getting-Started step "Turn live runs on" sent the operator to a page that could not
    do it. Turning it on stays deliberate: it goes through the audited service, and any
    later marker or dialogue change resets it (**C1**).
    """
    buyer = buyers_service.get_buyer(session, key)
    if payload.active is not None:
        buyer.active = payload.active
    if payload.requires_sign_out is not None:
        buyer.requires_sign_out = payload.requires_sign_out
    if payload.notes is not None:
        buyer.notes = payload.notes
    if payload.live_runs_enabled is not None:
        buyers_service.set_live_runs(session, key, payload.live_runs_enabled)
    session.flush()
    return _to_out(session, buyer)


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
    """What *would* change, computed by actually doing it and rolling back.

    The previous version hardcoded ``sales_recorded=0`` and ``accounts_marked_sold=[]``
    while promising to say what would change, which made the preview decorative — the one
    thing an operator wants before feeding a buyer's own messages into their books is a
    truthful list of what it will touch.

    Running the real ingest inside a savepoint and rolling it back is the only way to be
    exact: re-implementing the rules here would mean two answers that drift apart.
    """
    from ...domain.buyer_messages import parse_events

    buyer = buyers_service.get_buyer(session, key)
    savepoint = session.begin_nested()
    try:
        report = reconciliation.ingest(
            session, buyer, payload.messages, source=payload.source, actor="preview"
        )
        result = reconcile_result_out(report)
    finally:
        savepoint.rollback()

    result.unreadable = [m[:120] for m in payload.messages if not parse_events([m])][:20]
    return result


@router.post("/seed", response_model=list[BuyerOut])
def seed(
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> list[BuyerOut]:
    """Insert the four observed buyers. Existing rows are never overwritten."""
    buyers_service.seed_buyers(session)
    session.flush()
    return [_to_out(session, b) for b in buyers_service.list_buyers(session)]
