"""Buyers, and the money they say they owe us."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from ...domain.errors import ConflictError
from ...domain.money import format_cents
from ...domain.phones import mask
from ...infra.models import (
    AccountConversation,
    BuyerBalanceRow,
    BuyerChannel,
    BuyerChannelPost,
    BuyerCountryPrice,
    Offer,
    Sale,
    SellerAccount,
)
from ...services import buyers as buyers_service
from ...services import ledger, reconciliation
from ...worker import enqueue
from ..deps import db_session, require_operator, require_permission
from ..schemas import (
    BuyerBookOut,
    BuyerChannelOut,
    BuyerCountryOut,
    BuyerCreate,
    BuyerHealthCheckOut,
    BuyerOut,
    BuyerPatch,
    BuyerSalesByAccountOut,
    BuyerSourceOut,
    BuyerTemplateOut,
    CountryCloseRequest,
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


def _sources_for(session: Session, buyer) -> list[BuyerSourceOut]:
    """Which connected accounts have actually seen this buyer's chat.

    The join is the whole point: a buyer is pinned by ``peer_id``, and a seller's conversation
    scan stores the peer ids that account can see. Their intersection is an *observed* route,
    so the Buyers screen can say where its data came from instead of implying that every buyer
    is reachable from every account. With no `peer_id` there is nothing to match on and the
    honest answer is an empty list, not a guess.
    """
    if not buyer.peer_id:
        return []
    rows = session.execute(
        select(SellerAccount, func.max(AccountConversation.updated_at))
        .join(AccountConversation, AccountConversation.seller_account_id == SellerAccount.id)
        .where(AccountConversation.external_conversation_id == buyer.peer_id)
        .group_by(SellerAccount.id)
        .order_by(SellerAccount.id)
    ).all()
    return [
        BuyerSourceOut(
            phone=seller.phone,
            phone_masked=mask(seller.phone),
            label=seller.label or mask(seller.phone),
            username=seller.username or None,
            has_photo=bool(seller.has_photo),
            photo_at=seller.photo_at,
            authorized=bool(seller.authorized),
            active=bool(seller.active),
            seen_at=seen,
        )
        for seller, seen in rows
    ]


def _books_for(session: Session, buyer) -> list[BuyerBookOut]:
    """The buyer's books per connected account — the newest read for each.

    A buyer keeps a separate account per operator Telegram, so this is one entry per connected
    account that has read the buyer, newest-per-account. A legacy row read before per-account
    tracking has no owner and collapses into a single account-less entry (kept last)."""
    rows = session.execute(
        select(BuyerBalanceRow, SellerAccount)
        .join(SellerAccount, SellerAccount.id == BuyerBalanceRow.seller_account_id, isouter=True)
        .where(BuyerBalanceRow.buyer_id == buyer.id)
        .order_by(BuyerBalanceRow.fetched_at.desc())
    ).all()
    seen: set[int | None] = set()
    books: list[BuyerBookOut] = []
    for row, seller in rows:
        if row.seller_account_id in seen:
            continue
        seen.add(row.seller_account_id)
        books.append(
            BuyerBookOut(
                seller_phone=seller.phone if seller else None,
                seller_label=(seller.label or mask(seller.phone)) if seller else None,
                account_id=row.account_id,
                balance_cents=row.balance_cents,
                sold_count=row.sold_count,
                unverified_count=row.unverified_count,
                rank=row.rank,
                fetched_at=row.fetched_at,
            )
        )
    return books


def _channels_for(session: Session, buyer) -> list[BuyerChannelOut]:
    """The buyer's price feeds, with how many posts each has on record — so the picker can
    show a followed channel as already attached instead of offering to attach it again."""
    rows = session.execute(
        select(BuyerChannel, func.count(BuyerChannelPost.id))
        .join(BuyerChannelPost, BuyerChannelPost.channel_id == BuyerChannel.id, isouter=True)
        .where(BuyerChannel.buyer_id == buyer.id)
        .group_by(BuyerChannel.id)
        .order_by(BuyerChannel.id)
    ).all()
    return [
        BuyerChannelOut(
            id=channel.id,
            peer_id=channel.channel_peer_id,
            title=channel.title or "",
            username=channel.invite_or_handle or None,
            active=bool(channel.active),
            last_post_at=channel.last_post_at,
            posts=int(posts or 0),
        )
        for channel, posts in rows
    ]


def _price_summary(session: Session, buyer) -> tuple[int, int | None, object | None]:
    """Live countries, the best price among them, and when they were last observed."""
    row = session.execute(
        select(
            func.count(BuyerCountryPrice.country_iso),
            func.max(BuyerCountryPrice.price_cents),
            func.max(BuyerCountryPrice.observed_at),
        ).where(
            BuyerCountryPrice.buyer_id == buyer.id,
            BuyerCountryPrice.delisted_at.is_(None),
        )
    ).one()
    return int(row[0] or 0), (int(row[1]) if row[1] is not None else None), row[2]


def _sales_by_account(session: Session, buyer) -> list[BuyerSalesByAccountOut]:
    """Our sales and offers with this buyer, per account they went through — and through none.

    The card shows one of these once an account is picked, so "Sales" is that account's own
    trading with the buyer rather than the installation's all-time figure, which after a swap
    describes somebody the operator no longer is.
    """
    # Counted, not banked, exactly as `_to_out` below: a refused sale is on the books and
    # in the count, and its money went back. Summing it here made the figure change meaning
    # the moment an account was picked.
    sales_rows = session.execute(
        select(
            Offer.seller_account_id,
            func.count(Sale.id),
            func.coalesce(
                func.sum(case((Sale.rejected_at.is_(None), ledger.net_sql()), else_=0)), 0
            ),
        )
        .select_from(Sale)
        .join(Offer, Offer.id == Sale.offer_id, isouter=True)
        .where(Sale.buyer_id == buyer.id)
        .group_by(Offer.seller_account_id)
    ).all()
    offer_rows = session.execute(
        select(Offer.seller_account_id, func.count(Offer.id))
        .where(Offer.buyer_id == buyer.id)
        .group_by(Offer.seller_account_id)
    ).all()
    sellers = {row.id: row for row in session.scalars(select(SellerAccount))}
    offers_by = {seller_id: int(count) for seller_id, count in offer_rows}
    seen: set[int | None] = set()
    out: list[BuyerSalesByAccountOut] = []
    for seller_id in [*(sid for sid, _c, _a in sales_rows), *offers_by]:
        if seller_id in seen:
            continue
        seen.add(seller_id)
        # A dangling id — an account since deleted — reads as nobody, which is what it is.
        seller = sellers.get(seller_id) if seller_id is not None else None
        count, cents = next(
            ((int(c), int(a)) for sid, c, a in sales_rows if sid == seller_id), (0, 0)
        )
        out.append(
            BuyerSalesByAccountOut(
                phone=seller.phone if seller else None,
                phone_masked=mask(seller.phone) if seller else None,
                label=(seller.label or seller.username or mask(seller.phone))
                if seller
                else "Not traceable to an account",
                authorized=bool(seller.authorized) if seller else False,
                is_default=bool(seller.is_default) if seller else False,
                sales=count,
                revenue_cents=cents,
                revenue_display=format_cents(cents),
                offers=offers_by.get(seller_id, 0),
            )
        )
    out.sort(key=lambda row: (not row.authorized, not row.is_default, -row.sales))
    return out


def _to_out(session: Session, buyer) -> BuyerOut:
    # Counted, but not banked. A refused sale is still a sale on the books -- it happened, and
    # the card has always said so -- while the money went back, so it must not be added up.
    # Those are two different facts about one row and the card shows both: the count includes
    # it, the revenue does not, and `refused_count`/`refused_cents` below name it outright.
    sales = session.execute(
        select(
            func.count(Sale.id),
            func.coalesce(
                func.sum(case((Sale.rejected_at.is_(None), ledger.net_sql()), else_=0)), 0
            ),
        ).where(Sale.buyer_id == buyer.id)
    ).one()
    # The same two numbers again, for the accounts this app still holds.
    #
    # A buyer keeps separate books per Telegram account, and so does this one: after an
    # account is swapped out, the all-time figure is a fact about somebody the operator no
    # longer is. Showing 263 sales beside the buyer's own "31 accts" and calling both "Sales"
    # is how a page ends up lying with two true numbers.
    here = session.execute(
        select(
            func.count(Sale.id),
            func.coalesce(
                func.sum(case((Sale.rejected_at.is_(None), ledger.net_sql()), else_=0)), 0
            ),
        ).where(Sale.buyer_id == buyer.id, reconciliation.earned_here())
    ).one()
    offers = session.scalar(select(func.count(Offer.id)).where(Offer.buyer_id == buyer.id)) or 0
    offers_here = (
        session.scalar(
            select(func.count(Offer.id)).where(
                Offer.buyer_id == buyer.id,
                Offer.seller_account_id.in_(select(SellerAccount.id)),
            )
        )
        or 0
    )
    balance = session.scalar(
        select(BuyerBalanceRow)
        .where(BuyerBalanceRow.buyer_id == buyer.id)
        .order_by(BuyerBalanceRow.fetched_at.desc())
    )
    countries, best, observed = _price_summary(session, buyer)
    refused = session.execute(
        select(func.count(Sale.id), func.coalesce(func.sum(ledger.net_sql()), 0)).where(
            Sale.buyer_id == buyer.id, Sale.rejected_at.is_not(None)
        )
    ).one()
    lately = _lately(session, buyer)
    return BuyerOut(
        key=buyer.key,
        display_name=buyer.display_name,
        short_name=buyer.short_name,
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
        sales_count_here=int(here[0] or 0),
        revenue_cents_here=int(here[1] or 0),
        revenue_display_here=format_cents(int(here[1] or 0)),
        offers_count=offers,
        offers_count_here=offers_here,
        their_balance_cents=balance.balance_cents if balance else None,
        their_account_id=balance.account_id if balance else None,
        their_sold_count=balance.sold_count if balance else None,
        their_unverified_count=balance.unverified_count if balance else None,
        their_rank=balance.rank if balance else None,
        their_balance_at=balance.fetched_at if balance else None,
        their_books=_books_for(session, buyer),
        sales_by_account=_sales_by_account(session, buyer),
        sources=_sources_for(session, buyer),
        channels=_channels_for(session, buyer),
        price_countries=countries,
        best_price_cents=best,
        prices_observed_at=observed,
        refused_count=int(refused[0] or 0),
        refused_cents=int(refused[1] or 0),
        **lately,
    )


def _lately(session: Session, buyer) -> dict:
    """The last twenty-four hours of this buyer's bot, from the record: every message it sent
    to any connected account, and how many of them were a receipt, a credit or a refusal."""
    from datetime import timedelta

    from ...infra.db import utcnow
    from ...infra.models import BuyerMessage

    since = utcnow() - timedelta(hours=24)
    scope = (
        BuyerMessage.buyer_id == buyer.id,
        BuyerMessage.outgoing.is_(False),
    )
    total, newest = session.execute(
        select(func.count(BuyerMessage.id), func.max(BuyerMessage.sent_at)).where(*scope)
    ).one()
    kinds = dict(
        session.execute(
            select(BuyerMessage.event_kind, func.count())
            .where(*scope, BuyerMessage.sent_at >= since, BuyerMessage.event_kind.is_not(None))
            .group_by(BuyerMessage.event_kind)
        ).all()
    )
    recent = (
        session.scalar(
            select(func.count(BuyerMessage.id)).where(*scope, BuyerMessage.sent_at >= since)
        )
        or 0
    )
    return {
        "lately_messages": int(recent),
        "lately_received": int(kinds.get("received", 0)),
        "lately_sold": int(kinds.get("sold", 0)),
        "lately_refused": int(kinds.get("rejected", 0) + kinds.get("frozen", 0)),
        "last_message_at": newest if total else None,
    }


@router.get("", response_model=list[BuyerOut])
def list_buyers(
    active_only: bool = False,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> list[BuyerOut]:
    return [
        _to_out(session, b) for b in buyers_service.list_buyers(session, active_only=active_only)
    ]


@router.get("/templates", response_model=list[BuyerTemplateOut])
def list_templates(
    _: str = Depends(require_operator),
) -> list[BuyerTemplateOut]:
    """List available pre-configured integration templates for adding buyers."""
    return [BuyerTemplateOut.model_validate(t) for t in buyers_service.get_buyer_templates()]


@router.post(
    "",
    response_model=BuyerOut,
    status_code=201,
    dependencies=[Depends(require_permission("buyers.manage"))],
)
def create_buyer(
    payload: BuyerCreate,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> BuyerOut:
    """Create a new buyer profile from guided template or custom parameters."""
    # Only what was said. The model's own defaults, *no commands* and *no sign-out*, are answers to
    # the service, and won over the template's: a buyer added here had no price command.
    said = payload.model_dump(exclude_unset=True)
    buyer = buyers_service.create_buyer(session, said, actor=actor)
    session.flush()
    return _to_out(session, buyer)


@router.get("/{key}", response_model=BuyerOut)
def get_buyer(
    key: str,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> BuyerOut:
    return _to_out(session, buyers_service.get_buyer(session, key))


@router.get("/{key}/health", response_model=BuyerHealthCheckOut)
def get_buyer_health(
    key: str,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> BuyerHealthCheckOut:
    """Inspect Telegram connectivity and message freshness for a buyer."""
    health = buyers_service.check_buyer_health(session, key)
    return BuyerHealthCheckOut.model_validate(health)


@router.delete(
    "/{key}",
    dependencies=[Depends(require_permission("buyers.manage"))],
)
def delete_buyer(
    key: str,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> dict[str, Any]:
    """Delete a buyer configuration if they have no associated sales, offers, or runs."""
    buyers_service.delete_buyer(session, key, actor=actor)
    return {"ok": True, "deleted": key}


@router.patch(
    "/{key}", response_model=BuyerOut, dependencies=[Depends(require_permission("buyers.manage"))]
)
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

    ``supports_automated_settlement`` is the same story, found later and from the other end:
    a run answers to **both** of D53's switches, and this one had no field here either. The
    operator flipped live runs on for NewOne, went looking for the rest, and the Buyers page
    offered a tag reading *"settles manually"* and nothing to press — while three gates and
    the routing candidate query all still read the flag. It goes through its own audited
    setter, and unlike live runs it is **not** reset by a marker edit: it is about settling
    unattended, not about the rules a dry run read.
    """
    if payload.live_runs_enabled and payload.supports_automated_settlement is False:
        # One switch (**D266**), and this asks for both of its ends. Settling is the leave to sign
        # accounts out, so the *no* is not turned into a *yes*.
        raise ConflictError(
            "Live runs let a run sell to this buyer and settle the sale, which signs the account "
            "out. They cannot be turned on together with 'do not settle'."
        )
    buyer = buyers_service.get_buyer(session, key)
    if payload.display_name is not None:
        buyer.display_name = payload.display_name.strip()
    if payload.bot_handle is not None:
        handle = payload.bot_handle.strip()
        if handle and not handle.startswith("@"):
            handle = f"@{handle}"
        buyer.bot_handle = handle
    if payload.active is not None:
        buyer.active = payload.active
    if payload.requires_sign_out is not None:
        buyer.requires_sign_out = payload.requires_sign_out
    if payload.requires_2fa_password is not None:
        buyer.requires_2fa_password = payload.requires_2fa_password
    if payload.verification_seconds is not None:
        buyer.verification_seconds = payload.verification_seconds
    if payload.commands is not None:
        buyer.commands = payload.commands
    if payload.short_name is not None:
        # Blank clears it, and a cleared short name falls back to the display name rather than
        # leaving the Inventory cell empty — so this can be emptied without breaking a column.
        buyer.short_name = payload.short_name.strip() or None
    if payload.notes is not None:
        buyer.notes = payload.notes
    if payload.supports_automated_settlement is not None:
        # Before `set_live_runs`, so a request that opens both gates at once is refused by
        # the stricter of the two rather than half-applied: this setter is the one that can
        # refuse on the buyer's own shape (no script, not a mini-app).
        buyers_service.set_automated_settlement(session, key, payload.supports_automated_settlement)
    if payload.live_runs_enabled is not None:
        buyers_service.set_live_runs(session, key, payload.live_runs_enabled)
    session.flush()
    return _to_out(session, buyer)


@router.post(
    "/{key}/countries/{iso}/close",
    response_model=BuyerCountryOut,
    dependencies=[Depends(require_permission("buyers.manage"))],
)
def close_country(
    key: str,
    iso: str,
    payload: CountryCloseRequest | None = None,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> BuyerCountryOut:
    """Stop offering this country to this buyer until it is opened again (§242).

    The price stays on record and is drawn struck through; the run's pre-flight refuses
    with *you closed DE for this buyer*; the hourly price sync cannot reopen it.
    """
    row = buyers_service.close_country(
        session, key, iso, note=payload.note if payload else None, actor=actor
    )
    return BuyerCountryOut(
        buyer=key,
        country_iso=row.country_iso,
        closed_by=row.closed_by,
        note=row.note,
        since=row.last_full_at,
    )


@router.post(
    "/{key}/countries/{iso}/open",
    response_model=BuyerCountryOut,
    dependencies=[Depends(require_permission("buyers.manage"))],
)
def open_country(
    key: str,
    iso: str,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> BuyerCountryOut:
    """Lift the close. Opening a country that is not closed is the same state, not an error."""
    buyers_service.open_country(session, key, iso, actor=actor)
    return BuyerCountryOut(
        buyer=key, country_iso=iso.strip().lower(), closed_by=None, note=None, since=None
    )


@router.post(
    "/{key}/pin-peer",
    response_model=BuyerOut,
    dependencies=[Depends(require_permission("buyers.manage"))],
)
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


@router.post(
    "/{key}/reconcile",
    response_model=TaskOut,
    status_code=202,
    dependencies=[Depends(require_permission("buyers.manage"))],
)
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


@router.post(
    "/{key}/reconcile:preview",
    response_model=ReconcileResultOut,
    dependencies=[Depends(require_permission("buyers.manage"))],
)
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


@router.post(
    "/seed",
    response_model=list[BuyerOut],
    dependencies=[Depends(require_permission("buyers.manage"))],
)
def seed(
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> list[BuyerOut]:
    """Insert the buyers the app knows. Existing rows are never overwritten."""
    buyers_service.seed_buyers(session)
    session.flush()
    return [_to_out(session, b) for b in buyers_service.list_buyers(session)]
