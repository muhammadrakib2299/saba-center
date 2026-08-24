"""Prices, the buyer × country matrix, runs, offers and markers."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ...domain.classifier import Marker, danger_report, rules_version
from ...domain.errors import ConflictError, NotFoundError
from ...domain.phones import mask
from ...domain.states import Availability
from ...infra.db import utcnow
from ...infra.models import (
    Account,
    BuyerCountryPrice,
    BuyerMarker,
    Offer,
    PriceAlert,
    SellRun,
    Transcript,
)
from ...services import buyers as buyers_service
from ...services import pricing, selling
from ...worker import enqueue
from ..deps import db_session, require_operator
from ..schemas import (
    MarkerOut,
    MarkerRequest,
    MarkerTestResult,
    PriceIngestRequest,
    PriceRowOut,
    RunOut,
    RunRequest,
    SellOverviewOut,
    SellOverviewRequest,
    TaskOut,
)

router = APIRouter(tags=["selling"])


# ------------------------------------------------------------------- prices


@router.post("/buyers/{key}/prices", response_model=dict)
def ingest_prices(
    key: str,
    payload: PriceIngestRequest,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> dict:
    """Paste a `/list` or `/cap` reply in. An unreadable line never overwrites a good price."""
    buyer = buyers_service.get_buyer(session, key)
    report = pricing.ingest_price_list(session, buyer, payload.text, source=payload.source)
    return {
        "buyer": report.buyer_key,
        "parsed": report.parsed,
        "updated": report.updated,
        "unchanged": report.unchanged,
        "full_countries": report.full_countries,
        "unparsed": report.unparsed,
        "alerts": report.alerts,
    }


@router.get("/prices", response_model=list[PriceRowOut])
def list_prices(
    buyer: str | None = None,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> list[PriceRowOut]:
    stmt = select(BuyerCountryPrice)
    if buyer:
        stmt = stmt.where(BuyerCountryPrice.buyer_id == buyers_service.get_buyer(session, buyer).id)
    keys = {b.id: b.key for b in buyers_service.list_buyers(session)}
    return [
        PriceRowOut(
            buyer=keys.get(row.buyer_id, "?"),
            country_iso=row.country_iso,
            price_cents=row.price_cents,
            capacity=row.capacity,
            source=row.source,
            observed_at=row.observed_at,
            raw_line=row.raw_line,
        )
        for row in session.scalars(stmt.order_by(BuyerCountryPrice.country_iso))
    ]


@router.get("/prices/alerts", response_model=list[dict])
def price_alerts(
    session: Session = Depends(db_session), _: str = Depends(require_operator)
) -> list[dict]:
    keys = {b.id: b.key for b in buyers_service.list_buyers(session)}
    return [
        {
            "id": alert.id,
            "buyer": keys.get(alert.buyer_id, "?"),
            "country": alert.country_iso,
            "code": alert.code,
            "detail": alert.detail,
            "from_cents": alert.from_cents,
            "to_cents": alert.to_cents,
            "created_at": alert.created_at,
        }
        for alert in session.scalars(
            select(PriceAlert)
            .where(PriceAlert.acknowledged_at.is_(None))
            .order_by(PriceAlert.created_at.desc())
            .limit(100)
        )
    ]


# ---------------------------------------------------------------- the matrix


@router.post("/sell/overview", response_model=SellOverviewOut)
def overview(
    payload: SellOverviewRequest,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> SellOverviewOut:
    """Count, price, expected revenue, and the reason a cell is closed."""
    stmt = select(Account.country_iso, func.count(Account.id)).where(
        Account.deleted_at.is_(None),
        Account.availability == Availability.SELLABLE,
    )
    if payload.countries:
        stmt = stmt.where(Account.country_iso.in_([c.lower() for c in payload.countries]))
    if payload.phones:
        stmt = stmt.where(Account.phone.in_(payload.phones))

    stock = {
        iso: count
        for iso, count in session.execute(stmt.group_by(Account.country_iso)).all()
        if iso
    }
    grid = pricing.matrix(session, stock)
    return SellOverviewOut(**grid, sellable_total=sum(stock.values()))


# --------------------------------------------------------------------- runs


@router.post("/sell/runs", response_model=TaskOut, status_code=202)
def start_run(
    payload: RunRequest,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> TaskOut:
    """Queue a run. A live run is refused here unless every precondition already holds."""
    buyer = buyers_service.get_buyer(session, payload.buyer)
    if not payload.dry_run and not buyer.live_runs_enabled:
        raise ConflictError(
            f"{buyer.display_name} has no reviewed dry run under the current rules.",
            code="run.buyer_not_live_enabled",
        )
    task = enqueue(
        session,
        "sell_run",
        {
            "buyer": payload.buyer,
            "phones": payload.phones,
            "dry_run": payload.dry_run,
            "limit": payload.limit,
            "confirm_token": payload.confirm_token,
        },
    )
    return TaskOut.model_validate(task)


@router.get("/sell/runs", response_model=list[RunOut])
def list_runs(
    limit: int = 25,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> list[RunOut]:
    keys = {b.id: b.key for b in buyers_service.list_buyers(session)}
    return [
        RunOut(
            id=run.id,
            buyer=keys.get(run.buyer_id, "?"),
            state=str(run.state),
            dry_run=run.dry_run,
            candidate_count=run.candidate_count,
            offered=run.offered,
            sold=run.sold,
            duplicate=run.duplicate,
            failed=run.failed,
            unknown=run.unknown,
            earned_cents=run.earned_cents,
            stop_reason=run.stop_reason,
            started_at=run.started_at,
            ended_at=run.ended_at,
        )
        for run in session.scalars(
            select(SellRun).order_by(SellRun.started_at.desc()).limit(min(limit, 200))
        )
    ]


@router.get("/offers", response_model=list[dict])
def list_offers(
    run: int | None = None,
    verdict: str | None = None,
    unreviewed: bool = False,
    limit: int = 100,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> list[dict]:
    stmt = select(Offer).order_by(Offer.id.desc()).limit(min(limit, 500))
    if run:
        stmt = stmt.where(Offer.run_id == run)
    if verdict:
        stmt = stmt.where(Offer.verdict == verdict)
    if unreviewed:
        stmt = stmt.where(Offer.reviewed_at.is_(None))

    keys = {b.id: b.key for b in buyers_service.list_buyers(session)}
    return [
        {
            "id": offer.id,
            "run_id": offer.run_id,
            "phone_masked": mask(offer.account_phone),
            "buyer": keys.get(offer.buyer_id, "?"),
            "state": str(offer.state),
            "verdict": str(offer.verdict) if offer.verdict else None,
            "price_cents": offer.price_cents,
            "quoted_price_cents": offer.quoted_price_cents,
            "sign_out_required": offer.sign_out_required,
            "signed_out": offer.signed_out,
            "rules_version": offer.rules_version,
            "detail": offer.error_detail,
            "settled_at": offer.settled_at,
        }
        for offer in session.scalars(stmt)
    ]


@router.get("/offers/{offer_id}/transcript", response_model=dict)
def offer_transcript(
    offer_id: int,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> dict:
    """Buyer text, verbatim. Rendered as plain text by the UI, never as markup."""
    transcript = session.scalar(select(Transcript).where(Transcript.offer_id == offer_id))
    if transcript is None:
        raise NotFoundError(f"No transcript for offer {offer_id}.")
    return {
        "offer_id": offer_id,
        "messages": transcript.messages,
        "raw_reply": transcript.raw_reply,
    }


# ------------------------------------------------------------------- markers


@router.get("/buyers/{key}/markers", response_model=list[MarkerOut])
def list_markers(
    key: str,
    include_retired: bool = False,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> list[MarkerOut]:
    buyer = buyers_service.get_buyer(session, key)
    stmt = select(BuyerMarker).where(BuyerMarker.buyer_id == buyer.id)
    if not include_retired:
        stmt = stmt.where(BuyerMarker.retired_at.is_(None))
    return [
        MarkerOut(
            id=marker.id,
            kind=marker.kind,
            pattern=marker.pattern,
            is_regex=marker.is_regex,
            enabled=marker.enabled,
            source=marker.source,
            created_at=marker.created_at,
            retired_at=marker.retired_at,
        )
        for marker in session.scalars(stmt.order_by(BuyerMarker.id))
    ]


@router.post("/buyers/{key}/markers:test", response_model=MarkerTestResult)
def test_marker(
    key: str,
    payload: MarkerRequest,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> MarkerTestResult:
    """The danger report: how many past replies this edit would newly turn into a sale.

    Those are accounts that would have been signed out. Shown before saving, always.
    """
    buyer = buyers_service.get_buyer(session, key)
    current = selling.live_markers(session, buyer)
    proposed = [
        *current,
        Marker(id=-1, kind=payload.kind, pattern=payload.pattern, is_regex=payload.is_regex),
    ]

    transcripts = [
        (row.offer_id, row.raw_reply or "", None)
        for row in session.scalars(
            select(Transcript)
            .join(Offer, Offer.id == Transcript.offer_id)
            .where(Offer.buyer_id == buyer.id)
        )
    ]
    report = danger_report(transcripts, current, proposed)
    return MarkerTestResult(
        total_checked=report.total_checked,
        newly_destructive=report.newly_destructive,
        is_dangerous=report.is_dangerous,
        changed=report.changed[:50],
    )


@router.post("/buyers/{key}/markers", response_model=MarkerOut, status_code=201)
def add_marker(
    key: str,
    payload: MarkerRequest,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> MarkerOut:
    """Saving resets live runs: the rules changed, so the dry run must be redone (**C1**)."""
    buyer = buyers_service.get_buyer(session, key)
    marker = BuyerMarker(
        buyer_id=buyer.id,
        kind=payload.kind,
        pattern=payload.pattern,
        is_regex=payload.is_regex,
        source="operator",
    )
    session.add(marker)
    session.flush()
    buyer.live_runs_enabled = False
    buyer.rules_version = rules_version(selling.live_markers(session, buyer), buyer.dialogue)
    return MarkerOut(
        id=marker.id,
        kind=marker.kind,
        pattern=marker.pattern,
        is_regex=marker.is_regex,
        enabled=marker.enabled,
        source=marker.source,
        created_at=marker.created_at,
        retired_at=None,
    )


@router.delete("/buyers/{key}/markers/{marker_id}", response_model=dict)
def retire_marker(
    key: str,
    marker_id: int,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> dict:
    """Retired, never deleted, so `rules_version` stays traceable (**N4**)."""
    buyer = buyers_service.get_buyer(session, key)
    marker = session.get(BuyerMarker, marker_id)
    if marker is None or marker.buyer_id != buyer.id:
        raise NotFoundError(f"No marker {marker_id} for {key}.")
    marker.retired_at = utcnow()
    marker.enabled = False
    buyer.live_runs_enabled = False
    return {"retired": marker_id}
