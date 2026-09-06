"""The price engine.

Prices rank buyers; they never set a recorded sale price (**B26**, **D18**). That single
constraint is what makes a stale or mis-parsed list harmless: the worst it can do is
mis-rank a matrix, visibly, and the books stay correct because they take the credited
figure from the buyer's own confirmation.

**B29 lives here:** a line that fails to parse never overwrites a good price. The old value
stays, flagged stale, and the raw text goes to review.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.price_parsers import PriceQuote, parse_price_list
from ..domain.routing import BuyerQuote
from ..domain.states import Capacity
from ..infra.db import utcnow
from ..infra.logging import get_logger
from ..infra.models import (
    Buyer,
    BuyerCountryPrice,
    BuyerPriceHistory,
    CountryCapacity,
    PriceAlert,
)
from . import audit

log = get_logger("pricing")

#: A payout moving more than this in one update is worth a human glance before a run. The
#: ``.env`` default; the running value is Site Settings' ``price_drop_alert_percent`` (D61).
DROP_ALERT_PERCENT = 30

#: How old a price may be before the matrix shows it in amber and routing refuses it.
DEFAULT_MAX_AGE = timedelta(hours=6)


@dataclass
class PriceSyncReport:
    buyer_key: str
    parsed: int = 0
    updated: int = 0
    unchanged: int = 0
    unparsed: list[str] = field(default_factory=list)
    alerts: list[dict] = field(default_factory=list)
    full_countries: list[str] = field(default_factory=list)
    delisted: list[str] = field(default_factory=list)
    """Countries this buyer used to list and no longer does. Only ever set from a *complete*
    list, never from a paste that might be a fragment."""
    relisted: list[str] = field(default_factory=list)

    @property
    def summary(self) -> str:
        tail = f" · {len(self.delisted)} delisted" if self.delisted else ""
        return (
            f"{self.parsed} prices · {self.updated} changed · "
            f"{len(self.full_countries)} full · {len(self.unparsed)} unreadable" + tail
        )


def ingest_price_list(
    session: Session,
    buyer: Buyer,
    text: str,
    *,
    source: str = "command",
    actor: str = "operator",
    full_list: bool = False,
) -> PriceSyncReport:
    """Read a published price list into ``BuyerCountryPrice``.

    ``full_list`` says the text is the buyer's *whole* answer — what ``/cap`` or ``/start``
    returns — in which case a country's absence is meaningful and it is marked delisted. It
    defaults to False because a pasted fragment or a channel post is not evidence that
    everything missing has been dropped.
    """
    result = parse_price_list(text)
    report = PriceSyncReport(
        buyer_key=buyer.key, parsed=len(result.quotes), unparsed=result.unparsed
    )

    for quote in result.quotes:
        _upsert(session, buyer, quote, source, report)

    # An unreadable line the parser has since learned is no longer a fact about the feed.
    # The channel pass re-reads the same posts every minute, so the line that raised the
    # alert comes through again; when it does and is no longer reported unreadable, the
    # alert retires itself (§172) — the operator used to have to press *Seen* on each one.
    if result.quotes:
        _retire_learned(session, buyer, text, result.unparsed)

    if full_list and result.quotes:
        _sweep_delisted(session, buyer, {q.country_iso for q in result.quotes}, report)

    # One row per *distinct* line the parser could not read, not one per line per pass.
    #
    # This used to insert unconditionally, and the channel poll runs every sixty seconds: on
    # 2026-09-03 BOT - STAR's thirty-five unreadable lines had produced **972 rows in
    # thirty-four minutes**, on their way to about 41,000 a day, and the operator's only way to
    # clear one was an ack endpoint that takes a single id. An unreadable line is a standing
    # fact about the feed — "this shape is not understood" — and a fact does not become truer
    # by being written down a thousand times. The same line coming back on the next pass is
    # the same alert, so an open one is left alone and only a *new* shape is recorded.
    new_shapes = 0
    if result.unparsed:
        # One query for the whole pass, not one per line: a feed with thirty-five unreadable
        # lines would otherwise ask thirty-five times a minute for ever.
        open_shapes = set(
            session.scalars(
                select(PriceAlert.detail).where(
                    PriceAlert.buyer_id == buyer.id,
                    PriceAlert.code == "parse_failed",
                    PriceAlert.acknowledged_at.is_(None),
                    PriceAlert.detail.in_(result.unparsed),
                )
            )
        )
        for line in result.unparsed:
            if line not in open_shapes:
                session.add(PriceAlert(buyer_id=buyer.id, code="parse_failed", detail=line))
                # Guard the pass itself as well: the same line can appear twice in one list.
                open_shapes.add(line)
                new_shapes += 1
            report.alerts.append({"code": "parse_failed", "detail": line})

    # The audit trail records what *changed*. A poll that read the same list it read a minute
    # ago changed nothing, and writing a row for it is how the Activity log came to be sixteen
    # consecutive copies of `parsed: 0 · updated: 0` covering the sign-outs underneath. The
    # log line below still fires every pass, so the run log keeps the full cadence.
    changed = bool(report.updated or report.delisted or report.relisted or new_shapes)
    if changed:
        audit.record(
            session,
            action="prices.ingested",
            actor=actor,
            entity_type="buyer",
            entity_id=buyer.key,
            after={
                "parsed": report.parsed,
                "updated": report.updated,
                "unparsed": len(report.unparsed),
                "delisted": report.delisted,
                "relisted": report.relisted,
            },
        )
    log.info("prices.ingested", buyer=buyer.key, summary=report.summary)
    return report


def _retire_learned(session: Session, buyer: Buyer, text: str, unparsed: list[str]) -> int:
    """Acknowledge the open *unreadable* alerts whose line this pass read after all."""
    now = utcnow()
    retired = 0
    for alert in session.scalars(
        select(PriceAlert).where(
            PriceAlert.buyer_id == buyer.id,
            PriceAlert.code == "parse_failed",
            PriceAlert.acknowledged_at.is_(None),
        )
    ):
        line = (alert.detail or "").strip()
        if line and line in text and line not in unparsed:
            alert.acknowledged_at = now
            retired += 1
    if retired:
        log.info("prices.alerts_retired", buyer=buyer.key, retired=retired)
    return retired


def _sweep_delisted(
    session: Session, buyer: Buyer, listed: set[str], report: PriceSyncReport
) -> None:
    """Mark what this buyer has stopped listing, and un-mark what has come back.

    A buyer that no longer publishes a country is not buying it — a different fact from
    paying less, and from a price simply being old. The row is kept, never deleted, so the
    history stays truthful (**B19**) and the Prices screen can still say what they used to
    pay.
    """
    now = utcnow()
    for row in session.scalars(
        select(BuyerCountryPrice).where(BuyerCountryPrice.buyer_id == buyer.id)
    ):
        if row.country_iso in listed:
            if row.delisted_at is not None:
                row.delisted_at = None
                report.relisted.append(row.country_iso)
                # The country is back; the alert that said it had gone is answered (§172).
                for alert in session.scalars(
                    select(PriceAlert).where(
                        PriceAlert.buyer_id == buyer.id,
                        PriceAlert.code == "delisted",
                        PriceAlert.acknowledged_at.is_(None),
                        PriceAlert.detail.like(f"{row.country_iso.upper()} is no longer%"),
                    )
                ):
                    alert.acknowledged_at = now
        elif row.delisted_at is None:
            row.delisted_at = now
            report.delisted.append(row.country_iso)
            session.add(
                PriceAlert(
                    buyer_id=buyer.id,
                    code="delisted",
                    detail=(
                        f"{row.country_iso.upper()} is no longer in {buyer.display_name}'s "
                        f"list; it last paid {row.price_cents}c"
                    ),
                )
            )


def _upsert(
    session: Session, buyer: Buyer, quote: PriceQuote, source: str, report: PriceSyncReport
) -> None:
    existing = session.get(BuyerCountryPrice, (buyer.id, quote.country_iso))
    now = utcnow()

    if quote.capacity is Capacity.FULL:
        report.full_countries.append(quote.country_iso)
        capacity_row = session.get(CountryCapacity, (buyer.id, quote.country_iso))
        if capacity_row is None:
            session.add(
                CountryCapacity(
                    buyer_id=buyer.id,
                    country_iso=quote.country_iso,
                    last_full_at=now,
                    reopen_after_at=now + timedelta(hours=24),
                    note="published as Full in the price list",
                )
            )
        else:
            capacity_row.last_full_at = now
            capacity_row.reopen_after_at = now + timedelta(hours=24)
    elif quote.capacity is Capacity.OPEN:
        # The list says it is open again; let the matrix offer it.
        capacity_row = session.get(CountryCapacity, (buyer.id, quote.country_iso))
        if capacity_row is not None:
            session.delete(capacity_row)

    if existing is None:
        session.add(
            BuyerCountryPrice(
                buyer_id=buyer.id,
                country_iso=quote.country_iso,
                price_cents=quote.price_cents,
                dial_code=quote.dial_code,
                capacity=quote.capacity.value,
                qty_wanted=quote.qty_wanted,
                source=source,
                raw_line=quote.raw[:300],
                observed_at=now,
            )
        )
        report.updated += 1
    else:
        if existing.price_cents != quote.price_cents:
            _maybe_alert(session, buyer, quote, existing.price_cents, report)
            report.updated += 1
        else:
            report.unchanged += 1
        existing.price_cents = quote.price_cents
        existing.dial_code = quote.dial_code
        existing.capacity = quote.capacity.value
        existing.qty_wanted = quote.qty_wanted
        existing.source = source
        existing.raw_line = quote.raw[:300]
        existing.observed_at = now

    session.add(
        BuyerPriceHistory(
            buyer_id=buyer.id,
            country_iso=quote.country_iso,
            price_cents=quote.price_cents,
            capacity=quote.capacity.value,
            qty_wanted=quote.qty_wanted,
            source=source,
            seen_at=now,
        )
    )


def _maybe_alert(
    session: Session, buyer: Buyer, quote: PriceQuote, before: int, report: PriceSyncReport
) -> None:
    if before <= 0:
        return
    change = (quote.price_cents - before) / before * 100
    from . import app_settings

    if change > -float(app_settings.value("price_drop_alert_percent")):
        return
    session.add(
        PriceAlert(
            buyer_id=buyer.id,
            country_iso=quote.country_iso,
            code="price_drop",
            detail=f"{quote.country_iso.upper()} fell {abs(change):.0f}%",
            from_cents=before,
            to_cents=quote.price_cents,
        )
    )
    report.alerts.append(
        {
            "code": "price_drop",
            "country": quote.country_iso,
            "from_cents": before,
            "to_cents": quote.price_cents,
        }
    )


def quotes_for(
    session: Session,
    countries: list[str],
    *,
    offered_pairs: set[tuple[str, str]] | None = None,
    now=None,
) -> dict[str, list[BuyerQuote]]:
    """Assemble what each active buyer would pay for each country, with the reasons a
    buyer is not eligible attached rather than silently dropped."""
    now = now or utcnow()
    offered_pairs = offered_pairs or set()
    buyers = list(session.scalars(select(Buyer).order_by(Buyer.key)))

    prices = {
        (row.buyer_id, row.country_iso): row
        for row in session.scalars(
            select(BuyerCountryPrice).where(BuyerCountryPrice.country_iso.in_(countries))
        )
    }
    full = {
        (row.buyer_id, row.country_iso)
        for row in session.scalars(select(CountryCapacity))
        if row.reopen_after_at is None or row.reopen_after_at > now
    }

    out: dict[str, list[BuyerQuote]] = {}
    for iso in countries:
        row_quotes: list[BuyerQuote] = []
        for buyer in buyers:
            price = prices.get((buyer.id, iso))
            # A delisted country is not on offer at any price: the buyer stopped publishing
            # it. Keeping the stale number would route stock to a buyer that has said no.
            if price is not None and price.delisted_at is not None:
                price = None
            capacity = Capacity.FULL if (buyer.id, iso) in full else Capacity.OPEN
            age = int((now - price.observed_at).total_seconds()) if price else None
            row_quotes.append(
                BuyerQuote(
                    buyer_key=buyer.key,
                    price_cents=price.price_cents if price else None,
                    capacity=capacity,
                    price_age_seconds=age,
                    active=buyer.active,
                    live_runs_enabled=buyer.live_runs_enabled,
                    sold_rate=buyer.sold_rate,
                    already_offered=(buyer.key, iso) in offered_pairs,
                )
            )
        out[iso] = row_quotes
    return out


def matrix(session: Session, stock: dict[str, int]) -> dict:
    """The buyer × country grid: count, price, expected revenue, and why a cell is closed."""
    from ..domain.routing import plan

    quotes = quotes_for(session, list(stock))
    rows, total = plan(stock, quotes)
    staleness = [
        q.price_age_seconds for qs in quotes.values() for q in qs if q.price_age_seconds is not None
    ]
    return {
        "countries": [
            {
                "country": row.country_iso,
                "count": row.count,
                "best_buyer": row.buyer_key,
                "price_cents": row.price_cents,
                "expected_cents": row.expected_cents,
                "reason": row.reason,
                "per_buyer": [
                    {
                        "buyer": q.buyer_key,
                        "price_cents": q.price_cents,
                        "capacity": q.capacity.value,
                        "price_age_seconds": q.price_age_seconds,
                        "active": q.active,
                    }
                    for q in quotes[row.country_iso]
                ],
            }
            for row in rows
        ],
        "expected_total_cents": total,
        "price_age_seconds": min(staleness) if staleness else None,
        "unpriced_countries": [r.country_iso for r in rows if r.price_cents is None],
    }
