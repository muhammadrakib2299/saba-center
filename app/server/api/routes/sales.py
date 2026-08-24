"""Sales — the money, defensibly.

Integer arithmetic only. The date range is always explicit and always displayed: the
predecessor hid history behind a config date and nobody noticed (**C8**).
"""

from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ...domain.money import format_cents
from ...domain.phones import country_name, mask
from ...infra.db import utcnow
from ...infra.models import Buyer, Offer, Sale, SaleAdjustment, Transcript
from ..deps import db_session, require_operator
from ..schemas import Page, SaleOut, SalesSummaryOut

router = APIRouter(tags=["sales"])


def _range(from_: str | None, to: str | None) -> tuple[datetime, datetime]:
    end = datetime.fromisoformat(to) if to else utcnow()
    start = datetime.fromisoformat(from_) if from_ else end - timedelta(days=30)
    return start, end


@router.get("/sales", response_model=Page[SaleOut])
def list_sales(
    from_: str | None = None,
    to: str | None = None,
    buyer: str | None = None,
    country: str | None = None,
    page: int = 1,
    page_size: int = 50,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> Page[SaleOut]:
    start, end = _range(from_, to)
    stmt = (
        select(Sale, Buyer.key)
        .join(Buyer, Buyer.id == Sale.buyer_id)
        .where(Sale.sold_at >= start, Sale.sold_at <= end)
    )
    if buyer:
        stmt = stmt.where(Buyer.key == buyer)
    if country:
        stmt = stmt.where(Sale.account_country_iso == country.lower())

    total = session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    page = max(1, page)
    page_size = max(1, min(page_size, 200))
    rows = session.execute(
        stmt.order_by(Sale.sold_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).all()

    return Page[SaleOut](
        items=[
            SaleOut(
                id=sale.id,
                phone_masked=mask(sale.account_phone),
                country_iso=sale.account_country_iso,
                country_name=country_name(sale.account_country_iso),
                buyer=buyer_key,
                price_cents=sale.price_cents,
                price_display=format_cents(sale.price_cents),
                quoted_price_cents=sale.quoted_price_cents,
                price_source=sale.price_source,
                sold_at=sale.sold_at,
                verification_deadline_at=sale.verification_deadline_at,
                verified_at=sale.verified_at,
                source=sale.source,
            )
            for sale, buyer_key in rows
        ],
        page=page,
        page_size=page_size,
        total=total,
    )


@router.get("/sales/summary", response_model=SalesSummaryOut)
def summary(
    from_: str | None = None,
    to: str | None = None,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> SalesSummaryOut:
    start, end = _range(from_, to)
    window = (Sale.sold_at >= start, Sale.sold_at <= end)

    total_count, gross, quoted = session.execute(
        select(
            func.count(Sale.id),
            func.coalesce(func.sum(Sale.price_cents), 0),
            func.coalesce(func.sum(Sale.quoted_price_cents), 0),
        ).where(*window)
    ).one()

    adjustments = (
        session.scalar(
            select(func.coalesce(func.sum(SaleAdjustment.delta_cents), 0)).where(
                SaleAdjustment.sale_id.in_(select(Sale.id).where(*window))
            )
        )
        or 0
    )

    per_buyer = [
        {"buyer": key, "sales": int(count), "gross_cents": int(amount)}
        for key, count, amount in session.execute(
            select(Buyer.key, func.count(Sale.id), func.coalesce(func.sum(Sale.price_cents), 0))
            .join(Sale, Sale.buyer_id == Buyer.id)
            .where(*window)
            .group_by(Buyer.key)
            .order_by(func.sum(Sale.price_cents).desc())
        ).all()
    ]

    per_country = [
        {"country": iso or "??", "sales": int(count), "gross_cents": int(amount)}
        for iso, count, amount in session.execute(
            select(
                Sale.account_country_iso,
                func.count(Sale.id),
                func.coalesce(func.sum(Sale.price_cents), 0),
            )
            .where(*window)
            .group_by(Sale.account_country_iso)
            .order_by(func.sum(Sale.price_cents).desc())
        ).all()
    ]

    return SalesSummaryOut(
        from_=start,
        to=end,
        count=int(total_count or 0),
        gross_cents=int(gross or 0),
        quoted_cents=int(quoted or 0),
        adjustments_cents=int(adjustments),
        net_cents=int(gross or 0) + int(adjustments),
        net_display=format_cents(int(gross or 0) + int(adjustments)),
        per_buyer=per_buyer,
        per_country=per_country,
    )


@router.get("/sales/export.csv")
def export_csv(
    from_: str | None = None,
    to: str | None = None,
    reveal: bool = False,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
):
    """Phones are masked unless the operator explicitly asks otherwise.

    Leading =, +, - and @ are escaped: the export carries counterparty-authored text and a
    spreadsheet would otherwise treat it as a formula.
    """
    import csv
    import io

    from fastapi.responses import StreamingResponse

    start, end = _range(from_, to)
    rows = session.execute(
        select(Sale, Buyer.key)
        .join(Buyer, Buyer.id == Sale.buyer_id)
        .where(Sale.sold_at >= start, Sale.sold_at <= end)
        .order_by(Sale.sold_at.desc())
    ).all()

    def safe(value: object) -> str:
        text = "" if value is None else str(value)
        return "'" + text if text[:1] in ("=", "+", "-", "@") else text

    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(
        [
            "sold_at",
            "phone",
            "country",
            "buyer",
            "quoted_cents",
            "paid_cents",
            "price_source",
            "verified_at",
            "source",
            "raw_line",
        ]
    )
    for sale, buyer_key in rows:
        writer.writerow(
            [
                sale.sold_at.isoformat(),
                sale.account_phone if reveal else mask(sale.account_phone),
                sale.account_country_iso or "",
                buyer_key,
                sale.quoted_price_cents if sale.quoted_price_cents is not None else "",
                sale.price_cents,
                sale.price_source,
                sale.verified_at.isoformat() if sale.verified_at else "",
                sale.source,
                safe(sale.raw_price_line),
            ]
        )

    buffer.seek(0)
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="sales.csv"'},
    )


@router.get("/sales/{sale_id}/receipt", response_model=dict)
def receipt(
    sale_id: int,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> dict:
    """The buyer's own words, verbatim. Rendered as plain text — never as markup (**T-XSS**)."""
    sale = session.get(Sale, sale_id)
    if sale is None:
        from ...domain.errors import NotFoundError

        raise NotFoundError(f"No sale with id {sale_id}.")

    offer = session.get(Offer, sale.offer_id) if sale.offer_id else None
    transcript = (
        session.scalar(select(Transcript).where(Transcript.offer_id == offer.id))
        if offer is not None
        else None
    )
    return {
        "sale_id": sale.id,
        "phone_masked": mask(sale.account_phone),
        "buyer_id": sale.buyer_id,
        "price_cents": sale.price_cents,
        "quoted_price_cents": sale.quoted_price_cents,
        "raw_price_line": sale.raw_price_line,
        "verdict": str(offer.verdict) if offer and offer.verdict else None,
        "transcript": transcript.messages if transcript else [],
        "sold_at": sale.sold_at,
        "source": sale.source,
    }
