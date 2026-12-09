"""Prices, the buyer × country matrix, runs, offers and markers."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ...domain.classifier import Marker, danger_report, rules_version
from ...domain.errors import ConflictError, NotFoundError
from ...domain.phones import country_name, dial_code_for, mask
from ...domain.states import (
    TERMINAL_OFFER_STATES,
    Availability,
    OfferState,
    Verdict,
)
from ...infra.db import utcnow
from ...infra.models import (
    Account,
    BuyerCountryPrice,
    BuyerMarker,
    CountryCapacity,
    Offer,
    PriceAlert,
    Sale,
    SellerAccount,
    SellRun,
    Transcript,
)
from ...services import audit as audit_service
from ...services import buyers as buyers_service
from ...services import price_history, pricing, run_queue, selling
from ...worker import enqueue
from ..deps import (
    ApprovalRequired,
    Principal,
    asks_only,
    db_session,
    pc_only,
    require_operator,
    require_permission,
    require_principal,
    still_signed_in,
)
from ..schemas import (
    AlertAckRequest,
    BestPriceOut,
    LiveOfferOut,
    LiveRunOut,
    LiveSaleOut,
    MarkerOut,
    MarkerRequest,
    MarkerTestResult,
    PriceChangeOut,
    PriceHistoryOut,
    PriceIngestRequest,
    PriceMoveOut,
    PriceRowOut,
    PriceSyncOut,
    RealtimeCountryPriceOut,
    RealtimePricesOut,
    RealtimeSingleCountryOut,
    ReconcileInternalOut,
    RecoveryOut,
    ReviewRequest,
    RunCardOut,
    RunCurrentOut,
    RunOut,
    RunPreviewOut,
    RunPreviewRequest,
    RunRequest,
    SellerChoiceOut,
    SellOverviewOut,
    SellOverviewRequest,
    SkippedOut,
    TaskOut,
)

router = APIRouter(tags=["selling"])


# ------------------------------------------------------------------- prices


@router.post(
    "/buyers/{key}/prices",
    response_model=dict,
    dependencies=[Depends(require_permission("buyers.manage"))],
)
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


@router.post(
    "/buyers/{key}/prices/refresh",
    response_model=PriceSyncOut,
    dependencies=[Depends(require_permission("sell.run"))],
)
async def refresh_prices(key: str, _: str = Depends(require_operator)) -> PriceSyncOut:
    """Ask this buyer for its price list now, through your connected account."""
    from ...services.price_sync import sync_one

    return PriceSyncOut(**(await sync_one(key)).as_dict())


@router.post(
    "/prices/refresh",
    response_model=PriceSyncOut,
    dependencies=[Depends(require_permission("sell.run"))],
)
async def refresh_all_prices(_: str = Depends(require_operator)) -> PriceSyncOut:
    """Ask every active buyer, and read every attached channel."""
    from ...services.price_sync import sync_all

    return PriceSyncOut(**(await sync_all(actor="operator")).as_dict())


@router.get("/prices", response_model=list[PriceRowOut])
def list_prices(
    buyer: str | None = None,
    include_delisted: bool = Query(
        False,
        description="Also return countries the buyer has stopped publishing (`delisted_at` "
        "set). Off by default: a delisted price is not one a run can route to, and every "
        "other price read leaves it out.",
    ),
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> list[PriceRowOut]:
    stmt = select(BuyerCountryPrice)
    if buyer:
        stmt = stmt.where(BuyerCountryPrice.buyer_id == buyers_service.get_buyer(session, buyer).id)
    if not include_delisted:
        stmt = stmt.where(BuyerCountryPrice.delisted_at.is_(None))

    keys = {b.id: b.key for b in buyers_service.list_buyers(session)}
    # Countries the operator shut for a buyer (§242): the price stands, and is drawn as one
    # that will not be offered. One query for the whole list.
    closed = {
        (row.buyer_id, row.country_iso): row.closed_by
        for row in session.scalars(
            select(CountryCapacity).where(CountryCapacity.closed_by.is_not(None))
        )
    }
    return [
        PriceRowOut(
            buyer=keys.get(row.buyer_id, "?"),
            country_iso=row.country_iso,
            country_name=country_name(row.country_iso),
            dial_code=row.dial_code or dial_code_for(row.country_iso),
            price_cents=row.price_cents,
            capacity=row.capacity,
            qty_wanted=row.qty_wanted,
            source=row.source,
            observed_at=row.observed_at,
            raw_line=row.raw_line,
            closed_by=closed.get((row.buyer_id, row.country_iso)),
            delisted_at=row.delisted_at,
        )
        for row in session.scalars(stmt.order_by(BuyerCountryPrice.country_iso))
    ]


@router.get("/prices/best", response_model=list[BestPriceOut])
def best_prices(
    country: str | None = None,
    max_age_hours: int = 6,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> list[BestPriceOut]:
    """**Who pays most for each country, right now** — the routing answer, on its own.

    Everything needed to compute this already existed and was reachable from nowhere. The
    matrix (`POST /sell/overview`) answers it, but only *about stock you hold*: it takes a
    count per country and returns expected revenue, so a country with no accounts in it is
    simply absent. That is the right shape for the sell dialog and the wrong shape for
    anything asking what the market is doing — a pricing screen elsewhere, a decision about
    what to register next, an alert when a country becomes worth buying.

    So this asks the same two functions the run itself asks — ``pricing.quotes_for`` and
    ``routing.best_buyer`` — over every country **any buyer publishes**, with no reference to
    inventory. One row per country: the winner, what it pays, why it won, and every other
    buyer with the reason it did not, so a caller can show the whole column rather than
    trusting a single number it cannot check.

    ``max_age_hours`` is the staleness rule, exposed rather than assumed: a price nobody has
    confirmed for six hours still routes by default, and a caller that wants a tighter rule
    can say so instead of re-deriving one from ``observed_at``.
    """
    from ...domain.routing import best_buyer

    wanted: list[str] | None = None
    if country:
        iso = country.strip().lower()
        if len(iso) != 2 or not iso.isalpha():
            raise ConflictError("country must be a two-letter ISO code, like 'de'.")
        wanted = [iso]

    isos = sorted(
        {
            row
            for row in session.scalars(
                select(BuyerCountryPrice.country_iso).where(BuyerCountryPrice.delisted_at.is_(None))
            )
            if row
        }
    )
    if wanted is not None:
        # Asked about a country nobody prices: answer it rather than returning nothing, so
        # "no buyer wants Cape Verde" and "you spelled it wrong" are different replies.
        isos = wanted

    quotes = pricing.quotes_for(session, isos)
    max_age = max(1, int(max_age_hours)) * 3600
    out: list[BestPriceOut] = []
    for iso in isos:
        pick = best_buyer(iso, quotes.get(iso, []), max_price_age_seconds=max_age)
        best = next(
            (q for q in quotes.get(iso, []) if q.buyer_key == pick.buyer_key),
            None,
        )
        out.append(
            BestPriceOut(
                country_iso=iso,
                country_name=country_name(iso),
                dial_code=dial_code_for(iso),
                buyer=pick.buyer_key,
                price_cents=pick.price_cents,
                reason=pick.reason,
                price_age_seconds=best.price_age_seconds if best else None,
                alternatives=pick.alternatives,
            )
        )
    out.sort(key=lambda row: (-(row.price_cents or 0), row.country_iso))
    return out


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


@router.get("/prices/history", response_model=PriceHistoryOut)
def price_history_for(
    country: str,
    days: int = 30,
    buyer: str | None = None,
    seller: str | None = None,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> PriceHistoryOut:
    """One country, every buyer, as a step through time — plus the sales made there.

    Read out of ``buyer_price_history``, which took a row on every observation since June and
    was drawn nowhere (**M13**). Consecutive equal observations collapse into one point, so
    the line is flat between moves and the last point is the price as it stands now. ``seller``
    scopes the sale dots the way the Sales page is scoped (a phone, ``here``, ``none``).
    """
    iso = country.strip().lower()
    if len(iso) != 2 or not iso.isalpha():
        raise ConflictError("country must be a two-letter ISO code.")
    data = price_history.series(
        session, country_iso=iso, days=days, buyer_keys=[buyer] if buyer else None
    )
    data["country_name"] = country_name(iso)
    data["sales"] = price_history.sales_points(session, country_iso=iso, days=days, seller=seller)
    return PriceHistoryOut(**data)


@router.get("/prices/changes", response_model=list[PriceChangeOut])
def price_changes(
    hours: int = 24,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> list[PriceChangeOut]:
    """The last move per buyer × country inside the window, newest first — the ▲ / ▼ marks."""
    return [PriceChangeOut(**row) for row in price_history.changes(session, hours=hours)]


@router.get("/prices/moves", response_model=list[PriceMoveOut])
def price_moves(
    hours: int = 24 * 7,
    limit: int = 400,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> list[PriceMoveOut]:
    """Every move inside the window, newest first, whichever country — the pulse strip."""
    return [
        PriceMoveOut(**row, country_name=country_name(row["country_iso"]))
        for row in price_history.moves(session, hours=hours, limit=limit)
    ]


@router.get("/prices/sparklines", response_model=dict[str, list[int]])
def price_sparklines(
    days: int = 30,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> dict[str, list[int]]:
    """Daily closes per ``buyer:country``, oldest first, for a line in a matrix cell."""
    return price_history.sparklines(session, days=days)


def _parse_iso_filter(country: str | None) -> list[str] | None:
    if not country or not country.strip():
        return None
    isos: list[str] = []
    for part in country.split(","):
        iso = part.strip().lower()
        if not iso:
            continue
        if len(iso) != 2 or not iso.isalpha():
            raise ConflictError(
                f"Invalid country code '{part.strip()}'. Use two-letter ISO codes like 'us' or 'us,de'."
            )
        if iso not in isos:
            isos.append(iso)
    return isos or None


def _parse_buyer_filter(buyer: str | None) -> list[str] | None:
    if not buyer or not buyer.strip():
        return None
    keys = [part.strip() for part in buyer.split(",") if part.strip()]
    return keys or None


@router.get(
    "/prices/realtime",
    response_model=RealtimePricesOut,
    dependencies=[Depends(require_permission("prices.read"))],
)
def realtime_prices(
    response: Response,
    country: str | None = Query(
        default=None,
        description="Optional two-letter ISO country code or comma-separated list (e.g. 'us,de,bd').",
    ),
    buyer: str | None = Query(
        default=None,
        description="Optional buyer key or comma-separated buyer keys (e.g. 'tglion,botstar').",
    ),
    only_open: bool = Query(
        default=False,
        description="Return only countries with at least one open, non-stale buyer accepting accounts.",
    ),
    max_age_hours: int = Query(
        default=6,
        ge=1,
        le=168,
        description="Maximum age in hours before a price is flagged stale and excluded from best-buyer routing.",
    ),
    include_delisted: bool = Query(
        default=False,
        description="Also include countries a buyer has delisted (`delisted_at` set).",
    ),
    session: Session = Depends(db_session),
) -> RealtimePricesOut:
    """Read-only real-time prices check API (**D205**).

    Reachable both locally and remotely on ``center.sabamobela.com`` with an API key holding
    ``prices.read`` (or by a signed-in person). Returns per-country best prices, every buyer's
    quote, capacity, quantity wanted, age in seconds, and feed freshness — with zero stock,
    account, session or balance data.
    """
    response.headers["Cache-Control"] = "no-store"
    data = pricing.realtime_prices(
        session,
        countries=_parse_iso_filter(country),
        buyers=_parse_buyer_filter(buyer),
        only_open=only_open,
        max_age_hours=max_age_hours,
        include_delisted=include_delisted,
    )
    return RealtimePricesOut(**data)


@router.get(
    "/prices/realtime/stream",
    response_class=StreamingResponse,
    responses={
        200: {
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
            "description": "Server-Sent Events stream of live buyer price updates (read-only).",
        }
    },
    dependencies=[Depends(require_permission("prices.read"))],
)
async def realtime_prices_stream(
    request: Request,
    country: str | None = Query(
        default=None,
        description="Optional comma-separated ISO country codes to watch (e.g. 'us,de').",
    ),
    buyer: str | None = Query(
        default=None,
        description="Optional comma-separated buyer keys to watch.",
    ),
    snapshot: bool = Query(
        default=True,
        description="Send an initial `snapshot` frame with current prices immediately after `hello`.",
    ),
    max_age_hours: int = Query(default=6, ge=1, le=168),
    last_event_id_header: str | None = Header(default=None, alias="Last-Event-ID"),
    last_event_id: str | None = Query(default=None),
):
    """Real-time Server-Sent Events stream for buyer price changes (**D205**, read-only).

    Emits ``hello``, an optional initial ``snapshot``, then ``price.updated`` and public market
    ``price.alert`` frames as prices move, with a keep-alive comment every 15 seconds. Ends
    immediately if the caller's API key is revoked or session ends.
    """
    from ...services import live

    isos = _parse_iso_filter(country)
    buyers_filter = _parse_buyer_filter(buyer)
    return StreamingResponse(
        live.price_stream(
            request.is_disconnected,
            still_allowed=still_signed_in(request),
            last_event_id=last_event_id_header or last_event_id,
            countries=isos,
            buyers=buyers_filter,
            include_snapshot=snapshot,
            max_age_hours=max_age_hours,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


@router.get(
    "/prices/realtime/{country}",
    response_model=RealtimeSingleCountryOut,
    dependencies=[Depends(require_permission("prices.read"))],
)
def realtime_country_price(
    country: str,
    response: Response,
    buyer: str | None = Query(
        default=None,
        description="Optional comma-separated buyer keys to filter quotes.",
    ),
    max_age_hours: int = Query(default=6, ge=1, le=168),
    include_delisted: bool = Query(default=False),
    session: Session = Depends(db_session),
) -> RealtimeSingleCountryOut:
    """Real-time read-only price check for a single two-letter ISO country code (**D205**)."""
    isos = _parse_iso_filter(country)
    if not isos or len(isos) != 1:
        raise ConflictError("country must be a single two-letter ISO code, like 'us' or 'de'.")
    iso = isos[0]
    response.headers["Cache-Control"] = "no-store"
    data = pricing.realtime_prices(
        session,
        countries=[iso],
        buyers=_parse_buyer_filter(buyer),
        only_open=False,
        max_age_hours=max_age_hours,
        include_delisted=include_delisted,
    )
    if data["countries"]:
        country_row = data["countries"][0]
    else:
        country_row = {
            "country_iso": iso,
            "country_name": country_name(iso),
            "dial_code": dial_code_for(iso),
            "best_buyer": None,
            "best_price_cents": None,
            "best_price_usd": None,
            "best_age_seconds": None,
            "reason": "no buyer lists this country",
            "open_buyers": 0,
            "quotes": [],
        }
    return RealtimeSingleCountryOut(
        checked_at=data["checked_at"],
        max_age_hours=data["max_age_hours"],
        country=RealtimeCountryPriceOut(**country_row),
        buyers=data["buyers"],
    )


# ---------------------------------------------------------------- the matrix


@router.post(
    "/sell/overview",
    response_model=SellOverviewOut,
    # A question with a body: counts and prices, nothing written. A read-only key may ask.
    dependencies=[Depends(asks_only)],
)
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


@router.post(
    "/sell/runs/preview",
    response_model=RunPreviewOut,
    dependencies=[Depends(pc_only("Selling")), Depends(require_permission("sell.run"))],
)
def preview_run(
    payload: RunPreviewRequest,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_principal),
) -> RunPreviewOut:
    """What would happen, and — for a live run, **to a person** — the token that binds it.

    The token names the exact accounts. If the list changes between here and the run, the
    run is refused rather than executed against the wrong stock (**B15**).

    A program's key is shown the same preview and is given no token (review §7 item 6). The
    token is *I have looked at this list and I mean it*; a key that asks for it and presents
    it a millisecond later has looked at nothing.
    """
    from ...domain.money import format_cents
    from ...services import settlement

    buyer = buyers_service.get_buyer(session, payload.buyer)
    phones = payload.phones[: payload.limit] if payload.limit else payload.phones

    # Todo §29: ask the hub what other team computers have already offered or sold so the
    # preview shows cross-computer duplicates before the click. Offline-safe: a short timeout
    # falls back to cached marks and notes that the hub could not be reached.
    from ...infra import hub_client as _hub_client
    from ...services import hub_mode as _hub_mode
    from ...services import hub_offers as _hub_offers

    hub_lookup_missed = False
    if phones and _hub_client.base_url() and _hub_mode._token(session) is not None:
        reached, _ = _hub_offers.refresh_for_phones(session, phones, timeout=2.5)
        hub_lookup_missed = not reached

    # Exactly what the run would take, through the one filter the run itself applies
    # (`selling.eligible`), so the token issued here covers the set the run will verify it
    # against. The two used to be different filters: the token was minted over the sellable
    # subset and the run checked it against every phone ticked, so a selection with one held
    # or already-offered account in it could never start live.
    # `retry_tried` is **B6**'s deliberate re-offer, and the preview has to apply it or it
    # describes a different set than the run: the token is minted over the accounts named
    # here and `run_offers` verifies it against the accounts *it* takes. Retrying with a
    # token issued for the un-retried set is the "accounts changed since you confirmed"
    # refusal — which is why the flag was reachable from nothing in the browser.
    # **And one check** (**D143**): `eligible` asks each number the pre-flight's own question,
    # so the count, *Worth* and the token below cover only what the run will offer, and every
    # other number is named with the reason the pre-flight would have stopped it with.
    accounts, skipped = selling.eligible(
        session, buyer, phones, retry_tried=payload.retry_tried, dry_run=payload.dry_run
    )
    per_country: dict[str, int] = {}
    for account in accounts:
        iso = account.country_iso or "??"
        per_country[iso] = per_country.get(iso, 0) + 1

    # What this buyer pays for each country, and how many it says it still wants. A delisted
    # country is not on offer at any price -- the buyer stopped publishing it -- so it is *no
    # price* here, as everywhere else that routes (`pricing.quotes_for`). It used to be counted
    # as money at the last price the buyer had published.
    listed = {
        row.country_iso: row
        for row in session.scalars(
            select(BuyerCountryPrice).where(
                BuyerCountryPrice.buyer_id == buyer.id, BuyerCountryPrice.delisted_at.is_(None)
            )
        )
    }
    prices = {iso: row.price_cents for iso, row in listed.items()}
    # The estimate is what the buyer said it will take, not every account ticked: past its
    # published `qty_wanted` the rest most likely come back *country full* (`docs/TODO.md`, the
    # whole-project read, finding 3). A quantity it never published is no limit.
    expected = 0
    beyond: list[str] = []
    for iso, count in sorted(per_country.items()):
        row = listed.get(iso)
        if row is None:
            continue
        takes = count if row.qty_wanted is None else min(count, max(0, row.qty_wanted))
        expected += row.price_cents * takes
        if takes < count:
            beyond.append(
                f"{buyer.display_name} wants {row.qty_wanted} {iso.upper()} — {count - takes} "
                "more would most likely come back country full"
            )

    warnings: list[str] = []
    blockers: list[str] = []
    by_reason: dict[str, int] = {}
    for _phone, reason in skipped:
        by_reason[reason.text] = by_reason.get(reason.text, 0) + 1
    for reason, count in by_reason.items():
        warnings.append(f"{count} skipped — {reason}")
    unpriced = [iso for iso in per_country if iso not in prices]
    if unpriced:
        warnings.append(f"no price for {', '.join(sorted(unpriced))}")
    warnings.extend(beyond)
    if expected:
        warnings.append(f"expected revenue {format_cents(expected)}")
    # **R5**, said before the click. `run_offers` asks the breaker first and refuses a pool that
    # is down entirely; the preview never asked, so it drew a run ready to start that the first
    # click then failed. The breaker's warning — no exit proven with its credentials, or none
    # checked in a day — was computed and read by nobody (`docs/TODO.md`, finding 4).
    from ...services.proxies import breaker_open

    tripped, proxy_word = breaker_open(session)
    if tripped:
        blockers.append(
            f"proxy health check failed: {proxy_word} — fix the exits on Connects → Proxy "
            "before selling"
        )
    elif proxy_word:
        warnings.append(proxy_word)
    if hub_lookup_missed:
        warnings.append(
            "Could not reach the hub just now — offers made on other computers are checked "
            "against the last saved list only."
        )
    if not buyer.active:
        blockers.append(f"{buyer.display_name} is not active")
    if buyer.peer_id is None:
        blockers.append("this buyer has no pinned peer id")

    # A run — dry or live — talks to the buyer through the operator's own account. Without a
    # connected one it cannot start; say so here rather than failing inside the worker.
    from ...infra.models import SellerAccount

    if not session.scalar(
        select(SellerAccount.id).where(
            SellerAccount.authorized.is_(True), SellerAccount.active.is_(True)
        )
    ):
        blockers.append(
            "no connected Telegram account to sell through — connect one under Telegram accounts"
        )

    if not accounts:
        blockers.append("none of the ticked accounts can be offered right now")

    # What stops a *live* run only. Kept apart from `blockers` because a dry run is the
    # answer to both of them, and a modal that painted them as "this run cannot start" sent
    # the operator away from the one button that was the next step.
    live_blockers: list[str] = []
    if not buyer.live_runs_enabled:
        # Name the switch, not just the ritual.
        #
        # This used to read "dry-run first and read the transcripts", which describes what
        # an operator *should* do and not what actually lifts the block: reading a
        # transcript sets `reviewed_at` on an offer and never touches `live_runs_enabled`.
        # The flag moves in exactly one place — Buyers → the buyer's live-runs toggle — and
        # saying so is the difference between a blocker and a riddle.
        live_blockers.append(
            f"live runs are off for {buyer.display_name} — turn them on from the Buyers page"
        )
    if not buyer.supports_automated_settlement:
        # The other half of D53's pair, and this line is what the operator actually reads
        # when a live run will not arm. "settles manually in v1" named a release, not a
        # thing to do — and for a buyer whose automated path exists it was simply untrue.
        # The switch is on the Buyers page, beside the live-runs one.
        live_blockers.append(
            f"{buyer.display_name} is set to settle by hand — let runs settle it from the "
            "Buyers page"
        )
    # Safe mode is not a blocker here any more: a confirmed live run opens the door for
    # its own accounts, one at a time, the way a hand-sale does (**D48**). What gates it
    # is the buyer's live-runs switch above, this token, and the buyer's name typed in.

    # Who would do the talking. `run_offers` resolves this the same way — the account named,
    # else the first able one, oldest first — and used to resolve it silently at the moment the
    # run started. With one connected account that is invisible; with two it is a choice being
    # made for the operator, and this is the screen standing between them and an irreversible
    # action, so it says which.
    from ...domain.states import SellerRole
    from ...services.price_sync import seller_choices

    choices = seller_choices(session, SellerRole.OFFERS)
    busy_sellers = selling.sellers_running(session)
    # The same rule the run uses, so the modal names the account the run would actually take.
    # A preview that says "Default — 8801…115" and a run that then picks the other account is
    # the screen and the thing disagreeing about what is about to happen.
    # A named account that is mid-run is not a choice either: the run would refuse it as
    # `run.seller_busy` with the confirmation already spent. It falls through to the
    # mismatch below and is named as unable to sell right now.
    chosen = next(
        (
            row
            for row, ok, _ in choices
            if ok and row.phone == payload.seller_phone and row.id not in busy_sellers
        ),
        None,
    ) or next((row for row, ok, _ in choices if ok and row.id not in busy_sellers), None)
    if payload.seller_phone and chosen is not None and chosen.phone != payload.seller_phone:
        # Asked for one that cannot sell: say so here rather than let the run pick another.
        chosen = None
    if payload.seller_phone and chosen is None:
        blockers = [*blockers, f"{mask(payload.seller_phone)} cannot sell right now"]
    elif chosen is None:
        blockers = [
            *blockers,
            "No connected Telegram account can sell. Connect one on Connects → Telegram Accounts.",
        ]

    # Minted last, after *every* blocker is known. It used to be minted above the seller
    # check, so a preview that then said "no connected account can sell" still carried a
    # confirmation the dialog could present (`docs/TODO.md`, 2160). A blocked preview is not
    # a confirmation of anything.
    token = None
    expires = None
    phrase = None
    if (
        not payload.dry_run
        and not blockers
        and not live_blockers
        and principal.kind != "key"  # a confirmation is a person's
    ):
        token, _hash = settlement.issue_confirm_token(
            session, buyer_key=buyer.key, phones=[a.phone for a in accounts]
        )
        expires = utcnow() + settlement.CONFIRM_TTL
        phrase = buyer.display_name

    return RunPreviewOut(
        buyer=buyer.key,
        display_name=buyer.display_name,
        dry_run=payload.dry_run,
        seller_phone=chosen.phone if chosen else None,
        seller_label=(chosen.label or chosen.username or None) if chosen else None,
        # An account already mid-run is not eligible for a second, and the picker has to say so
        # *before* it is picked. `eligible`/`reason` is the shape that already exists for a
        # cooldown or a lost authorisation, so being busy uses it too.
        sellers=[
            SellerChoiceOut(
                phone=row.phone,
                phone_masked=mask(row.phone),
                label=row.label,
                username=row.username,
                eligible=ok and row.id not in busy_sellers,
                reason=(
                    f"already selling — run #{busy_sellers[row.id]}"
                    if row.id in busy_sellers
                    else reason
                ),
                is_default=bool(row.is_default),
            )
            for row, ok, reason in choices
        ],
        candidates=[mask(a.phone) for a in accounts],
        count=len(accounts),
        per_country=per_country,
        expected_revenue_cents=expected,
        rules_version=buyer.rules_version,
        warnings=warnings,
        blockers=blockers,
        live_blockers=live_blockers if not payload.dry_run else [],
        skipped=[
            SkippedOut(phone_masked=mask(phone), reason=reason.text, kind=reason.kind)
            for phone, reason in skipped
        ],
        eligible_phones=[a.phone for a in accounts],
        confirm_token=token,
        confirm_expires_at=expires,
        confirmation_phrase=phrase,
    )


@router.get("/sell/recovery", response_model=RecoveryOut)
def recovery_state(_: str = Depends(require_operator)) -> RecoveryOut:
    """What the last recovery pass found. Nothing is ever re-sent automatically.

    A read. This used to call `settlement.recover()` itself, which aborts every offer in
    flight and pauses every running run — so a browser prefetch or a health probe during a
    live run aborted the account the run was mid-offer on, and the balancer then read the
    seller as free. The pass is `POST /sell/recovery`, and only when nothing is running.
    """
    from ...services import settlement

    return RecoveryOut(**settlement.last_recovery())


@router.post(
    "/sell/recovery",
    response_model=RecoveryOut,
    dependencies=[Depends(pc_only("Selling")), Depends(require_permission("sell.run"))],
)
def run_recovery(
    session: Session = Depends(db_session), _: str = Depends(require_operator)
) -> RecoveryOut:
    """Run the recovery pass now — the one the app runs at startup — while nothing is running."""
    from ...services import settlement

    busy = settlement.runs_in_flight(session)
    if busy:
        raise ConflictError(
            f"Run #{busy[0]} is still going. The recovery pass rewrites every offer in flight, "
            "so it waits until no run is running.",
            code="run.in_progress",
        )
    session.commit()
    return RecoveryOut(**settlement.recover())


@router.get("/reports/reconciliation", response_model=ReconcileInternalOut)
def internal_reconciliation(
    session: Session = Depends(db_session), _: str = Depends(require_operator)
) -> ReconcileInternalOut:
    """Sales without a sign-out, sign-outs without a sale, offers stuck mid-door."""
    from ...services import settlement

    return ReconcileInternalOut(**settlement.reconcile_internal(session))


@router.post(
    "/offers/{offer_id}/settle",
    response_model=TaskOut,
    status_code=202,
    dependencies=[Depends(pc_only("Selling")), Depends(require_permission("sell.run"))],
)
def settle_offer(
    offer_id: int,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_principal),
) -> TaskOut:
    """Resume a settlement that stopped mid-door. Idempotent; never double-signs-out.

    **A person's resume opens the account's own safety window** (**D48**), the way a hand-sale
    recorded with its sign-out does (`manual_sales.record`). Safe mode is on by default and
    the door refuses on it first, so without a window this was a resume that could not resume:
    Inventory's *Sign out* answered *Sign-out queued* and the task died three times on
    `telegram.safe_mode` (`bugs.md`, 2026-11-18, G). The window is opened only for an offer the
    door would take (``check_sign_out_eligibility``), it is the door's to shut, and the task
    carries ``by_a_person`` so the worker opens it again for a resume that outlived a restart or
    a sign-out that failed and was relocked. Everything else is the door's to ask again: the
    run's token over this number, the receipt, the archive, the sale first.

    A program's key still queues the resume, as it always could, and opens nothing: ending our
    session on a number is a person's act (review §7 item 6, as the hand-sale's own sign-out).
    """
    from ...services import safety
    from ...services.settlement import check_sign_out_eligibility

    offer = session.get(Offer, offer_id)
    if offer is None:
        raise NotFoundError(f"No offer {offer_id}.")
    by_a_person = principal.kind != "key"
    if by_a_person and not offer.signed_out and check_sign_out_eligibility(session, offer).eligible:
        safety.defuse(offer.account_phone)
    # Named with its account, so `claim_one`'s per-account guard can see it: a settle claimed
    # while something else was dialling the number used to be a refusal (`account_in_use`)
    # that burned an attempt, three of which made the task dead. Now it waits its turn.
    account_id = session.scalar(select(Account.id).where(Account.phone == offer.account_phone))
    task = enqueue(
        session,
        "settle_offer",
        {"offer_id": offer_id, "by_a_person": by_a_person},
        idempotency_key=f"settle:{offer_id}",
        account_id=account_id,
    )
    if by_a_person and not (task.payload or {}).get("by_a_person"):
        # A resume a key queued is still waiting: a person's word now stands behind it.
        task.payload = {**(task.payload or {}), "by_a_person": True}
    return TaskOut.model_validate(task)


@router.post(
    "/sell/runs",
    response_model=TaskOut,
    status_code=202,
    dependencies=[Depends(pc_only("Selling")), Depends(require_permission("sell.run"))],
)
def start_run(
    payload: RunRequest,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_principal),
) -> TaskOut:
    """Queue a run. A live run is refused here unless every precondition already holds.

    **And a live run is a person's to start** (review §7 item 6). It offers real accounts
    and signs them out when they are taken, so it asks for the confirmation the preview
    issued — and a key holding ``sell.run`` could ask for that and present it a millisecond
    later. Refused before the token is looked at, so a token a person was given is not spent
    by a program trying it. A dry run offers nothing and needs nobody's yes.
    """
    if not payload.dry_run and principal.kind == "key":
        raise ApprovalRequired(
            "A live run offers real accounts and signs them out, so a person has to say "
            "yes to it. Ask for one with POST /api/v1/approvals/live-run (the same buyer "
            "and phones): it appears on the bell, a signed-in person approves or refuses "
            "it, and GET /api/v1/approvals/{id} says what became of it.",
            details={"ask": "/api/v1/approvals/live-run"},
        )
    buyer = buyers_service.get_buyer(session, payload.buyer)
    # The same steps, in the same order, as a run a person approves for a program
    # (`services/approvals`): both are refused the same things (`services/run_queue`).
    run_queue.live_runs_must_be_on(buyer, dry_run=payload.dry_run)
    if not payload.dry_run and not payload.confirm_token:
        raise ConflictError(
            "A live run needs the confirmation the preview issued for exactly these accounts.",
            code="run.confirm_token_invalid",
        )
    run_queue.nothing_queued_may_overlap(session, payload.phones)

    # The confirmation is verified — and spent — *here*, at the click. Its five-minute life
    # used to be measured when the worker started the run, so a live run confirmed while
    # another occupied the only connected account was dead on arrival once it had queued for
    # six minutes: *"That confirmation has expired"*, no run row, no console, one dead task in
    # the bell (2026-11-01 review, §5.2). The run is handed the fingerprint of the set the
    # operator confirmed, and checks the set it is about to touch against that — the raw
    # token never reaches the queue, so `GET /tasks/{id}` cannot serve it either.
    #
    # **And the set itself** (the merge review of 2026-11-18, finding 1): the numbers the
    # person said yes to, exactly as the preview counted them. A run that waits in the queue
    # cannot work them out again — a verification goes stale, a wait runs out — and asked
    # afresh it was refused whole for it. It offers these, and only these.
    confirm_set_hash: str | None = None
    confirmed: list[str] | None = None
    if not payload.dry_run:
        from ...services import settlement

        selected = payload.phones[: payload.limit] if payload.limit else payload.phones
        taken, _skipped = selling.eligible(
            session, buyer, selected, retry_tried=payload.retry_tried
        )
        confirmed = [account.phone for account in taken]
        settlement.verify_confirm_token(
            session, payload.confirm_token or "", buyer_key=payload.buyer, phones=confirmed
        )
        confirm_set_hash = settlement.account_set_hash(confirmed)

    task = run_queue.put_on_the_queue(
        session,
        buyer_key=payload.buyer,
        phones=payload.phones,
        dry_run=payload.dry_run,
        limit=payload.limit,
        confirm_set_hash=confirm_set_hash,
        seller_phone=payload.seller_phone,
        retry_tried=payload.retry_tried,
        sign_out_at_end=payload.sign_out_at_end,
        confirmed_phones=confirmed,
    )
    return TaskOut.model_validate(task)


#: What each run handed over and booked — defined once, in the service, where the bell reads it
#: too (§271).
booked_by_run = selling.booked_by_run


def _newest_first():
    """Runs, most recent first — with the id as the tiebreaker.

    ``started_at`` alone is not an order. Starting three workflows takes about as long as three
    clicks, and SQLite stores the timestamp to the second, so all three carry the same one and
    come back in whatever order the file happens to hold them. That is not merely a shuffled
    board: Inventory opens the console on ``runs()[0]`` to show *the run you just started*, and
    a tie there opens somebody else's conversation.
    """
    return select(SellRun).order_by(SellRun.started_at.desc(), SellRun.id.desc())


#: Run states where "what is it doing now" is still a live question. A completed run's last
#: account is history; printing it as *current* is the board claiming work that finished.
#:
#: The set itself lives in `services.selling`, which is where startup recovery reads it to
#: decide which rows a dead process left standing. It was written out here, in
#: `sellers.delete` and in the web's `LIVE_RUN_STATES` — four copies of one list, and a
#: recovery that disagreed with any of them would leave a run live on a screen it had just
#: closed.
_LIVE_RUN_STATES = set(selling.LIVE_RUN_STATES)


def _sellers_map(session: Session) -> dict[int, tuple[str, str | None]]:
    """`{id: (phone, label)}` for every connected account — one query, like `keys` above."""
    return {
        row.id: (row.phone, row.label or row.username or None)
        for row in session.scalars(select(SellerAccount))
    }


def _run_out(
    run: SellRun,
    keys: dict[int, str],
    booked: dict[int, tuple[int, int]],
    sellers: dict[int, tuple[str, str | None]] | None = None,
) -> RunOut:
    count, cents = booked.get(run.id, (0, 0))
    return RunOut(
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
        booked=count,
        booked_cents=cents,
        stop_reason=run.stop_reason,
        started_at=run.started_at,
        ended_at=run.ended_at,
        seller_phone=(sellers or {}).get(run.seller_account_id or -1, (None, None))[0],
        seller_label=(sellers or {}).get(run.seller_account_id or -1, (None, None))[1],
        sign_out_at_end=bool((run.params or {}).get("sign_out_at_end")),
    )


@router.get("/sell/runs", response_model=list[RunOut])
def list_runs(
    limit: int = 25,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> list[RunOut]:
    keys = {b.id: b.key for b in buyers_service.list_buyers(session)}
    runs = list(session.scalars(_newest_first().limit(min(limit, 200))))
    booked = booked_by_run(session, [run.id for run in runs])
    return [_run_out(run, keys, booked, _sellers_map(session)) for run in runs]


@router.get("/sell/runs/live", response_model=list[RunCardOut])
def runs_board(
    limit: int = 12,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> list[RunCardOut]:
    """Every selling workflow at once — the board behind the *Live runs* button.

    Runs overlap now (§148: one per connected account), so *"how is the selling going"* stopped
    being a question about one run. Twenty German numbers through one Telegram account and
    thirty Venezuelan through another are two conversations with two bots, and the only screen
    that could show either of them was a modal you had to open one at a time.

    This is the list that page reads, and it is deliberately **one request for all of them**.
    The obvious build — a `/live` call per card — re-sends every offer's whole transcript for
    every run, several times a second, to draw a line of text. Here each run costs three
    columns and the offers are fetched once for the whole board.

    Finished runs come back too, most recent first. A board that empties the moment the last
    run ends is a page you cannot check afterwards, which is the complaint §121 left behind
    when the run list came off Inventory.
    """
    keys = {b.id: b for b in buyers_service.list_buyers(session)}
    runs = list(session.scalars(_newest_first().limit(min(limit, 50))))
    if not runs:
        return []

    run_ids = [run.id for run in runs]
    booked = booked_by_run(session, run_ids)
    sellers = _sellers_map(session)

    # Every offer for every run on the board, in one pass. Only the columns the card needs —
    # an offer row carries a transcript-shaped amount of detail this page never shows.
    rows = session.execute(
        select(
            Offer.run_id, Offer.id, Offer.account_phone, Offer.stage, Offer.stage_at, Offer.state
        )
        .where(Offer.run_id.in_(run_ids))
        .order_by(Offer.run_id, Offer.id)
    ).all()

    done: dict[int, int] = {}
    current: dict[int, tuple[int, str, str | None, object]] = {}
    last: dict[int, tuple[int, str, str | None, object]] = {}
    for run_id, offer_id, phone, stage, stage_at, state in rows:
        rid = int(run_id)
        stage_name = str(stage) if stage else None
        entry = (int(offer_id), str(phone), stage_name, stage_at)
        last[rid] = entry
        if state in TERMINAL_OFFER_STATES:
            done[rid] = done.get(rid, 0) + 1
        # The console's own rule, so the two screens never name different accounts: the first
        # offer that has started and has not reached `done`.
        if rid not in current and stage_name is not None and stage_name != "done":
            current[rid] = entry

    # One country lookup for the handful of numbers that could reach the screen — which is
    # both maps, not just `current`: a run between its last offer finishing and the run row
    # being closed falls back to `last`, and a phone missing from here draws a blank flag.
    live_phones = [entry[1] for entry in (*current.values(), *last.values())] or [""]
    countries = {
        a.phone: a.country_iso
        for a in session.scalars(select(Account).where(Account.phone.in_(live_phones)))
    }

    cards: list[RunCardOut] = []
    for run in runs:
        buyer = keys.get(run.buyer_id)
        base = _run_out(run, {bid: b.key for bid, b in keys.items()}, booked, sellers)
        # A finished run has no current account — the last one it touched is history, not news.
        entry = None
        if run.state in _LIVE_RUN_STATES:
            # The account in flight; failing that the last one it reached, for the seconds
            # between the final offer finishing and the run recording that it is over. An
            # offer with no stage at all has not started, and standing in for one would put a
            # number on screen under a dash.
            entry = current.get(run.id) or last.get(run.id)
            if entry is not None and entry[2] is None:
                entry = None
        iso = countries.get(entry[1]) if entry else None
        cards.append(
            RunCardOut(
                **base.model_dump(),
                display_name=buyer.display_name if buyer else None,
                done=done.get(run.id, 0),
                current=(
                    RunCurrentOut(
                        offer_id=entry[0],
                        phone_masked=mask(entry[1]),
                        country_iso=iso,
                        country_name=country_name(iso),
                        stage=entry[2],
                        stage_at=entry[3],
                    )
                    if entry
                    else None
                ),
            )
        )
    return cards


@router.get("/sell/runs/{run_id}/live", response_model=LiveRunOut)
def live_run(
    run_id: int,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> LiveRunOut:
    """A run as it happens — every offer's live stage, its separate states, and its timeline.

    This is what the console watches while a run is talking to a buyer. Nothing in it is
    computed for effect: ``stage`` is what the dialogue published as it walked the buyer's own
    script (submit the number → **the buyer asks for the code** → send it → "Account received"),
    and ``timeline`` is the transcript it wrote as it went. The login code never appears — it is
    recorded as ``«login code»`` at the moment it is sent.

    The dimensions are kept apart on purpose. *Where the conversation is* (`stage`), *where the
    ledger is* (`state`), *what the buyer answered* (`verdict`), *what happened to the credential*
    (`handover_ack` / `signed_out`) and *whether the money is ours* (`sale`) are five different
    questions, and a single status column can only answer one of them.
    """
    run = session.get(SellRun, run_id)
    if run is None:
        raise NotFoundError(f"No run {run_id}.")

    buyers = {b.id: b for b in buyers_service.list_buyers(session)}
    buyer = buyers.get(run.buyer_id)

    offers = list(session.scalars(select(Offer).where(Offer.run_id == run_id).order_by(Offer.id)))
    ids = [o.id for o in offers] or [0]
    sales = {s.offer_id: s for s in session.scalars(select(Sale).where(Sale.offer_id.in_(ids)))}
    scripts = {
        t.offer_id: t
        for t in session.scalars(select(Transcript).where(Transcript.offer_id.in_(ids)))
    }
    phones = [o.account_phone for o in offers] or [""]
    countries = {
        a.phone: a.country_iso
        for a in session.scalars(select(Account).where(Account.phone.in_(phones)))
    }

    items = []
    for offer in offers:
        iso = countries.get(offer.account_phone)
        sale = sales.get(offer.id)
        script = scripts.get(offer.id)
        items.append(
            LiveOfferOut(
                offer_id=offer.id,
                phone_masked=mask(offer.account_phone),
                phone=offer.account_phone,
                country_iso=iso,
                country_name=country_name(iso),
                buyer=buyer.key if buyer else "?",
                stage=str(offer.stage) if offer.stage else None,
                stage_at=offer.stage_at,
                state=str(offer.state),
                verdict=str(offer.verdict) if offer.verdict else None,
                quoted_price_cents=offer.quoted_price_cents,
                price_cents=offer.price_cents,
                otp_received=bool(offer.otp_received),
                handover_ack=offer.handover_ack_at is not None,
                reviewed=offer.reviewed_at is not None,
                sign_out_required=bool(offer.sign_out_required),
                signed_out=bool(offer.signed_out),
                contacted=offer.sent_at is not None,
                detail=offer.error_detail,
                dry_run=bool(offer.dry_run),
                sale=(
                    LiveSaleOut(
                        id=sale.id,
                        price_cents=sale.price_cents,
                        verification_deadline_at=sale.verification_deadline_at,
                        verified_at=sale.verified_at,
                        blocked_at=sale.blocked_at,
                        rejected_at=sale.rejected_at,
                    )
                    if sale is not None
                    else None
                ),
                timeline=list(script.messages or []) if script is not None else [],
            )
        )

    params = run.params or {}
    booked_count, booked_cents = booked_by_run(session, [run.id]).get(run.id, (0, 0))
    return LiveRunOut(
        id=run.id,
        buyer=buyer.key if buyer else "?",
        display_name=buyer.display_name if buyer else None,
        state=str(run.state),
        dry_run=bool(run.dry_run),
        candidate_count=run.candidate_count,
        offered=run.offered,
        sold=run.sold,
        duplicate=run.duplicate,
        failed=run.failed,
        unknown=run.unknown,
        earned_cents=run.earned_cents,
        booked=booked_count,
        booked_cents=booked_cents,
        stop_reason=run.stop_reason,
        started_at=run.started_at,
        ended_at=run.ended_at,
        offers=items,
        skipped=[
            SkippedOut(
                phone_masked=mask(str(entry.get("phone", ""))),
                phone=str(entry.get("phone", "")),
                reason=str(entry.get("reason", "")),
                # Empty for a run recorded before the kind existed — the sentence beside it
                # was always the thing on screen, and it is still there.
                kind=str(entry.get("kind", "")),
            )
            for entry in (params.get("skipped") or [])
            if isinstance(entry, dict)
        ],
        error=params.get("error") or None,
        seller_phone=(_sellers_map(session)).get(run.seller_account_id or -1, (None, None))[0],
        seller_label=(_sellers_map(session)).get(run.seller_account_id or -1, (None, None))[1],
        sign_out_at_end=bool(params.get("sign_out_at_end")),
    )


@router.post(
    "/sell/runs/{run_id}/stop",
    response_model=RunOut,
    dependencies=[Depends(require_permission("sell.run"))],
)
def stop_run(
    run_id: int,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> RunOut:
    """Stop a run after the account it is on.

    OPERATIONS §3's incident playbook opens with *"A live run is behaving strangely. Stop
    it."* This is the thing that does it. The current offer finishes — including its
    settlement — so a run is never abandoned half-way through the one-way door.
    """
    run = selling.request_stop(session, run_id)
    session.flush()
    keys = {b.id: b.key for b in buyers_service.list_buyers(session)}
    return _run_out(run, keys, booked_by_run(session, [run.id]), _sellers_map(session))


@router.post(
    "/sell/runs/{run_id}/emergency-stop",
    response_model=RunOut,
    dependencies=[Depends(require_permission("sell.run"))],
)
def emergency_stop_run(
    run_id: int,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> RunOut:
    """Emergency halt: immediately abort the selling run and stop remaining accounts."""
    run = selling.request_stop(session, run_id, emergency=True)
    session.flush()
    keys = {b.id: b.key for b in buyers_service.list_buyers(session)}
    return _run_out(run, keys, booked_by_run(session, [run.id]), _sellers_map(session))


@router.post(
    "/offers/{offer_id}/review",
    response_model=dict,
    dependencies=[Depends(require_permission("sell.run"))],
)
def review_offer(
    offer_id: int,
    payload: ReviewRequest | None = None,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> dict:
    """Mark a reply as read, and clear it from the queue.

    Nothing set ``reviewed_at`` except a manual sale, so the "replies nobody has read"
    counter only ever grew — a number that cannot go down stops being read.
    """
    offer = session.get(Offer, offer_id)
    if offer is None:
        raise NotFoundError(f"No offer {offer_id}.")
    offer.reviewed_at = utcnow()
    audit_service.record(
        session,
        action="offer.reviewed",
        entity_type="offer",
        entity_id=offer_id,
        after={"verdict": str(offer.verdict) if offer.verdict else None},
        note=payload.note if payload else None,
    )
    return {"offer_id": offer_id, "reviewed_at": offer.reviewed_at}


@router.post(
    "/prices/alerts/{alert_id}/ack",
    response_model=dict,
    dependencies=[Depends(require_permission("sell.run"))],
)
def acknowledge_alert(
    alert_id: int,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> dict:
    """Acknowledge a price alert.

    ``acknowledged_at`` was filtered on and never written, so the "Needs a look" panel was
    permanent and grew without bound.
    """
    alert = session.get(PriceAlert, alert_id)
    if alert is None:
        raise NotFoundError(f"No price alert {alert_id}.")
    alert.acknowledged_at = utcnow()
    return {"alert_id": alert_id, "acknowledged_at": alert.acknowledged_at}


@router.post(
    "/prices/alerts:ack",
    response_model=dict,
    dependencies=[Depends(require_permission("sell.run"))],
)
def acknowledge_alerts(
    payload: AlertAckRequest,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> dict:
    """Acknowledge the alerts a notice stood for — what marking it read in the bell sends (§259).

    The single-alert route above has existed since the *Needs a look* strip, and nothing has
    called it since that strip went (§172): the client defined it twice and drew it nowhere.
    The bell names the alerts behind a price-cut notice (``NoticeOut.alert_ids``), so reading
    the notice is the act. Ids already acknowledged are passed over and not counted — the bell
    sends what it was shown, and a second tab shows the same — and an unknown id is ignored
    rather than refused, because the alert may have closed itself a moment before.
    """
    now = utcnow()
    acknowledged = [
        alert.id
        for alert in session.scalars(
            select(PriceAlert).where(
                PriceAlert.id.in_(payload.ids), PriceAlert.acknowledged_at.is_(None)
            )
        )
    ]
    for alert_id in acknowledged:
        alert = session.get(PriceAlert, alert_id)
        assert alert is not None
        alert.acknowledged_at = now
    if acknowledged:
        audit_service.record(
            session,
            action="price_alerts.acknowledged",
            actor=actor,
            entity_type="price_alert",
            entity_id=",".join(str(i) for i in acknowledged)[:120],
            after={"ids": acknowledged},
        )
    return {"acknowledged": len(acknowledged), "ids": acknowledged}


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
        # "Unreviewed" means *waiting on a person*, not merely "never explicitly reviewed".
        # Nobody signs off a successful sale, so filtering on `reviewed_at` alone counted
        # every settled offer and made the number on the Sell screen meaningless. The two
        # things a person actually has to look at are a reply the classifier could not
        # place, and an offer that ended flagged.
        stmt = stmt.where(
            Offer.reviewed_at.is_(None),
            # An acknowledged hand-over reads `unknown` by design (D29) — it is not
            # waiting on anybody.
            Offer.handover_ack_at.is_(None),
            or_(
                Offer.verdict == Verdict.UNKNOWN,
                Offer.verdict.is_(None),
                Offer.state == OfferState.NEEDS_ATTENTION,
            ),
        )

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


@router.post(
    "/buyers/{key}/markers:test",
    response_model=MarkerTestResult,
    # *What would this marker change?* — read off the transcripts; nothing is saved.
    dependencies=[Depends(asks_only)],
)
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


@router.post(
    "/buyers/{key}/markers",
    response_model=MarkerOut,
    status_code=201,
    dependencies=[Depends(require_permission("buyers.manage"))],
)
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


@router.delete(
    "/buyers/{key}/markers/{marker_id}",
    response_model=dict,
    dependencies=[Depends(require_permission("buyers.manage"))],
)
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
