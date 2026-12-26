"""Sales — the money, defensibly.

Integer arithmetic only. The date range is always explicit and always displayed: the
predecessor hid history behind a config date and nobody noticed (**C8**).
"""

from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import case, func, select
from sqlalchemy import true as sa_true
from sqlalchemy.orm import Session

from ...domain.errors import NotFoundError
from ...domain.money import format_cents
from ...domain.phones import country_name, dial_code_for, mask, mask_in
from ...infra.db import utcnow
from ...infra.models import Buyer, Offer, Sale, SaleAdjustment, SellerAccount, Transcript
from ...services import audit, ledger, reconciliation, refusals, sellers
from ...services.auth import Principal
from ..deps import (
    db_session,
    require_a_persons_word,
    require_operator,
    require_permission,
)
from ..downloads import attachment
from ..schemas import (
    Page,
    SaleAdjustRequest,
    SaleOut,
    SaleRefusalOut,
    SaleRefuseRequest,
    SalesByAccountOut,
    SalesSummaryOut,
)

router = APIRouter(tags=["sales"])

#: What `price_source` says when the buyer confirmed a sale without ever naming a figure.
#: BOT - STAR's offer arrives on an inline button, which is not message text, so 144 real
#: sales on this machine carry no amount. They are sales; they are not zero-pound sales.
UNSTATED = "unstated"


def _verified() -> object:
    return Sale.verified_at.is_not(None)


def _rejected() -> object:
    return Sale.rejected_at.is_not(None)


def _blocked() -> object:
    """Waiting on our sign-out, and neither refused nor since confirmed.

    A blocked sale the operator marks verified by hand keeps its ``blocked_at`` — ``verify_sale``
    writes only ``verified_at``, so *Back to waiting* returns it to where it was — and while this
    left verified sales in, that sale was money in two buckets at once: the Sales tile added the
    two and read *$1.80 agreed* over one $0.90 sale (§271). Reconciliation's own credit clears
    ``blocked_at``; a hand verification is the one path that does not.
    """
    return Sale.blocked_at.is_not(None), Sale.rejected_at.is_(None), Sale.verified_at.is_(None)


def _pending() -> object:
    """Agreed, and none of the three verdicts has landed. Not "unverified": a rejected sale
    is not pending, and a blocked one is not waiting on anybody."""
    return (
        Sale.verified_at.is_(None),
        Sale.rejected_at.is_(None),
        Sale.blocked_at.is_(None),
    )


def _status_clause(status: str):
    """One definition of each state, used by the table filter and by the tiles above it.

    They were never written down twice, because they were never written down once — the page
    counted `verified_at is not null` in one place and the API summed everything in another,
    and nothing made them agree.
    """
    from sqlalchemy import and_

    if status == "verified":
        return _verified()
    if status == "rejected":
        return _rejected()
    if status == "blocked":
        return and_(*_blocked())
    if status == "pending":
        return and_(*_pending())
    # An unrecognised value selects everything rather than nothing: a typo in a URL should
    # not silently empty the ledger.
    return sa_true()


def _status_of(sale: Sale) -> str:
    """The status :func:`_status_clause` finds this sale under, for a row of the CSV."""
    if sale.rejected_at is not None:
        return "rejected"
    if sale.verified_at is not None:
        return "verified"
    return "pending" if sale.blocked_at is None else "blocked"


#: How far back "no `from_` given" reaches. Far enough to mean *all of it*: this table is
#: the ledger, and a caller that names no window is asking for the history, not for a month
#: of it. It used to be 30 days — which is the very thing **C8** records as the predecessor's
#: bug, three lines under a docstring that says the range is always explicit. Nothing on this
#: machine predates 2026-08, so ten years is "everything" with room to spare.
_ALL_TIME_DAYS = 3650


def _range(from_: str | None, to: str | None) -> tuple[datetime, datetime]:
    """The window, always explicit — including when the caller did not name one.

    A default that silently truncates is worse than no default: the page still draws a total,
    the operator still reads it as *the* total, and the number shrinks every day as the window
    slides forward over their own history. Callers that genuinely want a month say so.
    """
    end = datetime.fromisoformat(to) if to else utcnow()
    start = datetime.fromisoformat(from_) if from_ else end - timedelta(days=_ALL_TIME_DAYS)
    return start, end


@router.get("/sales", response_model=Page[SaleOut])
def list_sales(
    from_: str | None = None,
    to: str | None = None,
    buyer: str | None = None,
    country: str | None = None,
    seller: str | None = None,
    status: str | None = None,
    priced: str | None = None,
    page: int = 1,
    page_size: int = 50,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> Page[SaleOut]:
    """``seller`` narrows the population, and takes four shapes:

    * omitted — every sale in the window;
    * ``here`` — sold through **any** account this app still holds (the §126 scope);
    * ``none`` — sold through **no** account: reconstructed from a deleted account's chat,
      or recorded by hand with no observed seller;
    * a **phone number** — sold through that one account, which is what a page following the
      connected account asks for.

    A number that is not connected is not an error: it selects nothing, which is the honest
    answer to "what did this account earn" about an account the app does not hold.

    ``status`` and ``priced`` narrow the same population the summary reports on, so a figure
    on a tile can be clicked back to the rows behind it rather than only described.
    """
    start, end = _range(from_, to)
    # The seller rides along on the row rather than being looked up per sale: the same outer
    # join the summary's `by_account` does, and outer for the same reason — a sale whose offer
    # names no seller (a deleted account's chat, a hand sale) must still appear, saying so.
    stmt = (
        select(
            Sale,
            Buyer.key,
            SellerAccount.label,
            SellerAccount.username,
            SellerAccount.phone,
            # What this app read the buyer as saying when it handed a number back. Off the
            # join that is already here for the seller, so the buyer's last word on a refused
            # sale costs no extra query.
            Offer.error_detail,
        )
        .join(Buyer, Buyer.id == Sale.buyer_id)
        .outerjoin(Offer, Offer.id == Sale.offer_id)
        .outerjoin(SellerAccount, SellerAccount.id == Offer.seller_account_id)
        .where(Sale.sold_at >= start, Sale.sold_at <= end)
    )
    if buyer:
        stmt = stmt.where(Buyer.key == buyer)
    if country:
        stmt = stmt.where(Sale.account_country_iso == country.lower())
    if status:
        stmt = stmt.where(_status_clause(status))
    if priced == "priced":
        stmt = stmt.where(Sale.price_source != UNSTATED)
    elif priced == "unstated":
        stmt = stmt.where(Sale.price_source == UNSTATED)
    if seller == "here":
        stmt = stmt.where(reconciliation.earned_here())
    elif seller == "none":
        stmt = stmt.where(reconciliation.earned_by_nobody())
    elif seller:
        stmt = stmt.where(reconciliation.earned_by(seller))

    total = session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    page = max(1, page)
    page_size = max(1, min(page_size, 200))
    rows = session.execute(
        stmt.order_by(Sale.sold_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ).all()

    # One grouped query for the whole page rather than one per row.
    adjustments: dict[int, int] = dict(
        session.execute(
            select(SaleAdjustment.sale_id, func.sum(SaleAdjustment.delta_cents))
            .where(SaleAdjustment.sale_id.in_([sale.id for sale, *_ in rows] or [0]))
            .group_by(SaleAdjustment.sale_id)
        ).all()  # type: ignore[arg-type]
    )

    return Page[SaleOut](
        items=[
            SaleOut(
                id=sale.id,
                phone=sale.account_phone,
                phone_masked=mask(sale.account_phone),
                country_iso=sale.account_country_iso,
                country_name=country_name(sale.account_country_iso),
                dial_code=dial_code_for(sale.account_country_iso),
                buyer=buyer_key,
                price_cents=sale.price_cents,
                # "not stated", not "$0.00". The row model is the only description of this
                # sale some consumer will ever see, and a currency-formatted zero asserts the
                # buyer paid nothing — which is a different claim from "the buyer never said".
                # The Sales table already drew a dash here; the API was still saying $0.00
                # underneath it, so the two disagreed about the same 144 rows.
                price_display=(
                    "not stated"
                    if sale.price_source == UNSTATED
                    else format_cents(sale.price_cents)
                ),
                quoted_price_cents=sale.quoted_price_cents,
                price_source=sale.price_source,
                sold_at=sale.sold_at,
                verification_deadline_at=sale.verification_deadline_at,
                verified_at=sale.verified_at,
                blocked_at=sale.blocked_at,
                rejected_at=sale.rejected_at,
                source=sale.source,
                # The buyer's own sentence: its confirmation, or its refusal once there is
                # one — after a buyer hands a number back, its own receipt is the sentence
                # that stopped being true.
                said=(refused_detail if sale.rejected_at else None) or sale.raw_price_line,
                seller_label=sellers.display_name(seller_label, seller_username, seller_phone),
                seller_phone_masked=mask(seller_phone) if seller_phone else None,
                adjustment_cents=int(adjustments.get(sale.id, 0)),
                net_cents=sale.price_cents + int(adjustments.get(sale.id, 0)),
            )
            for (
                sale,
                buyer_key,
                seller_label,
                seller_username,
                seller_phone,
                refused_detail,
            ) in rows
        ],
        page=page,
        page_size=page_size,
        total=total,
    )


@router.get("/sales/summary", response_model=SalesSummaryOut)
def summary(
    from_: str | None = None,
    to: str | None = None,
    seller: str | None = None,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> SalesSummaryOut:
    """The same three shapes ``/sales`` takes — omitted, ``here``, or one account's number.

    It has to take the same filter as ``/sales`` or the tiles describe a different population
    from the table beneath them, which is worse than either number alone.
    """
    start, end = _range(from_, to)
    window: tuple = (Sale.sold_at >= start, Sale.sold_at <= end)
    if seller == "here":
        window = (*window, reconciliation.earned_here())
    elif seller == "none":
        window = (*window, reconciliation.earned_by_nobody())
    elif seller:
        window = (*window, reconciliation.earned_by(seller))
    # **Money is never a refused sale's** (the money audit, 2026-11-18). `gross`, `net`, the
    # daily line and the two breakdowns added up every sale in the window, a refused one
    # included — money the buyer had given back, on a page whose own *Refused* tile counted it
    # as nothing — while the Dashboard, the Buyers page and the bell had always left it out.
    # A refused sale is still a sale: `count` and the four status tiles keep it.
    earning: tuple = (*window, Sale.rejected_at.is_(None))

    (
        total_count,
        gross,
        quoted,
        quoted_count,
        quoted_paid,
        unpriced_total,
    ) = session.execute(
        select(
            func.count(Sale.id),
            func.coalesce(
                func.sum(case((Sale.rejected_at.is_(None), Sale.price_cents), else_=0)), 0
            ),
            func.coalesce(func.sum(Sale.quoted_price_cents), 0),
            # How many rows the quote actually covers, and what *those* rows were paid. A
            # bare `SUM(quoted)` against a full `SUM(paid)` compares different populations:
            # only some sales carry a quote, so "promised vs paid" read as a shortfall the
            # size of every unquoted sale.
            func.count(Sale.quoted_price_cents),
            func.coalesce(
                func.sum(case((Sale.quoted_price_cents.is_not(None), Sale.price_cents), else_=0)),
                0,
            ),
            func.coalesce(func.sum(case((Sale.price_source == UNSTATED, 1), else_=0)), 0),
        ).where(*window)
    ).one()

    # The corrections of the sales `gross` counts, and no others: `net` is `gross` plus these,
    # so a refused sale's correction must go wherever its price went.
    adjustments = (
        session.scalar(
            select(func.coalesce(func.sum(SaleAdjustment.delta_cents), 0)).where(
                SaleAdjustment.sale_id.in_(select(Sale.id).where(*earning))
            )
        )
        or 0
    )

    # What the page's headline tile is actually about: a buyer that paid less than it quoted.
    # `net` is the price plus any adjustment, the same arithmetic the row shows.
    _adjust = (
        select(func.coalesce(func.sum(SaleAdjustment.delta_cents), 0))
        .where(SaleAdjustment.sale_id == Sale.id)
        .correlate(Sale)
        .scalar_subquery()
    )
    _under = (
        Sale.quoted_price_cents.is_not(None),
        (Sale.price_cents + _adjust) < (Sale.quoted_price_cents),
    )
    shortfall_count, shortfall_cents = session.execute(
        select(
            func.count(Sale.id),
            func.coalesce(func.sum(Sale.quoted_price_cents - (Sale.price_cents + _adjust)), 0),
        ).where(*window, *_under)
    ).one()

    # Past the deadline rather than merely unverified. A sale with no deadline is not overdue:
    # nothing was promised about when, so nothing is late.
    overdue_count = (
        session.scalar(
            select(func.count(Sale.id)).where(
                *window,
                *_pending(),
                Sale.verification_deadline_at.is_not(None),
                Sale.verification_deadline_at < utcnow(),
            )
        )
        or 0
    )
    # Blocked, and past the deadline the buyer named with its block (**D142**): stuck all the
    # same, and on the bell's overdue notice. Its own count, because `overdue_count` is taken
    # out of the waiting sales on the page and a blocked sale was never one of them.
    overdue_blocked_count = (
        session.scalar(
            select(func.count(Sale.id)).where(
                *window,
                *_blocked(),
                Sale.verification_deadline_at.is_not(None),
                Sale.verification_deadline_at < utcnow(),
            )
        )
        or 0
    )

    # One point per day, net of adjustments, built here rather than in the browser. The page
    # used to fetch every row in the window -- page by page, up to the server's 200 cap -- for
    # no reason but this chart and a client-side filter the API can already do.
    #
    # `func.date` over a UTC timestamp: the buckets are calendar days in UTC, which is what the
    # browser was already doing with `sold_at.slice(0, 10)`.
    #
    # Money, so a refused sale is neither a point nor a count on it (`earning`).
    daily = [
        {"day": str(day), "net_cents": int(cents or 0), "count": int(rows_on_day or 0)}
        for day, cents, rows_on_day in session.execute(
            select(
                func.date(Sale.sold_at),
                func.coalesce(func.sum(ledger.net_sql()), 0),
                func.count(Sale.id),
            )
            .where(*earning)
            .group_by(func.date(Sale.sold_at))
            .order_by(func.date(Sale.sold_at))
        ).all()
    ]

    # `unpriced` travels with every total on this endpoint, because without it a zero is
    # ambiguous and the page has to guess. BOT - STAR confirms a sale without ever naming a
    # figure — its offer is on an inline button, which is not message text — so 140 real
    # sales sum to 0 and read as "earned nothing" beside two buyers that state their amounts.
    # The count is what lets the UI print "not stated" rather than "$0.00".
    unpriced_sum = func.coalesce(func.sum(case((Sale.price_source == UNSTATED, 1), else_=0)), 0)

    # The bars beside the tiles, by buyer and by country: what each earned. Not refused
    # (`earning`), and **net of corrections** (`ledger.net_sql`, **B19**) — these summed the
    # booked figure alone, so a correction moved the tiles above them and not the bars, and a
    # buyer's bar carried money it had given back. `gross_cents` stays beside it, the booked
    # figure of the same sales.
    net_sum = func.coalesce(func.sum(ledger.net_sql()), 0)

    per_buyer = [
        {
            "buyer": key,
            "sales": int(count),
            "gross_cents": int(amount),
            "net_cents": int(net),
            "unpriced": int(unpriced),
        }
        for key, count, amount, net, unpriced in session.execute(
            select(
                Buyer.key,
                func.count(Sale.id),
                func.coalesce(func.sum(Sale.price_cents), 0),
                net_sum,
                unpriced_sum,
            )
            .join(Sale, Sale.buyer_id == Buyer.id)
            .where(*earning)
            .group_by(Buyer.key)
            .order_by(net_sum.desc(), func.count(Sale.id).desc())
        ).all()
    ]

    per_country = [
        {
            "country": iso or "??",
            "sales": int(count),
            "gross_cents": int(amount),
            "net_cents": int(net),
            "unpriced": int(unpriced),
        }
        for iso, count, amount, net, unpriced in session.execute(
            select(
                Sale.account_country_iso,
                func.count(Sale.id),
                func.coalesce(func.sum(Sale.price_cents), 0),
                net_sum,
                unpriced_sum,
            )
            .where(*earning)
            .group_by(Sale.account_country_iso)
            .order_by(net_sum.desc(), func.count(Sale.id).desc())
        ).all()
    ]

    # Where each sale on the books came from. `elsewhere_count` below says how many name no
    # account this app still holds; this says *why*, and the two are different shapes. On the
    # operator's machine 642 of 659 sales were reconstructed from the ninety-day history of a
    # Telegram account that has since been deleted, and no scope control can separate those
    # from a hand sale — both have a NULL seller, for different reasons. `sales.source` is a
    # typed column that already knows.
    by_source = {
        str(source or "unknown"): int(count)
        for source, count in session.execute(
            select(Sale.source, func.count(Sale.id)).where(*window).group_by(Sale.source)
        ).all()
    }

    # The window split by the account it went through — unfiltered, so the account picker
    # can print every choice with its count before one is chosen. A signed-out account keeps
    # its row and its history and is listed with `authorized=False`, which is what stops it
    # reading as the current account's trading.
    by_account = [
        {
            "phone": phone,
            "phone_masked": mask(phone) if phone else None,
            # The same helper the row now uses, so the entry in the picker and the cell in the
            # column beneath it cannot come to name one account two ways.
            "label": sellers.display_name(label, username, phone) or "Not traceable to an account",
            "authorized": bool(authorized),
            "is_default": bool(is_default),
            "count": int(count),
            "gross_cents": int(cents),
        }
        for phone, label, username, authorized, is_default, count, cents in session.execute(
            select(
                SellerAccount.phone,
                SellerAccount.label,
                SellerAccount.username,
                SellerAccount.authorized,
                SellerAccount.is_default,
                func.count(Sale.id),
                func.coalesce(func.sum(Sale.price_cents), 0),
            )
            .select_from(Sale)
            .join(Offer, Offer.id == Sale.offer_id, isouter=True)
            .join(SellerAccount, SellerAccount.id == Offer.seller_account_id, isouter=True)
            .where(Sale.sold_at >= start, Sale.sold_at <= end)
            .group_by(SellerAccount.id)
            .order_by(
                SellerAccount.authorized.desc().nulls_last(),
                SellerAccount.is_default.desc().nulls_last(),
                func.count(Sale.id).desc(),
            )
        ).all()
    ]

    # How much of the window is *not* this app's own accounts — the number that explains a
    # total which does not match what a buyer says about the account you are signed in as.
    elsewhere = (
        session.scalar(
            select(func.count(Sale.id)).where(
                Sale.sold_at >= start, Sale.sold_at <= end, ~reconciliation.earned_here()
            )
        )
        or 0
    )

    # Money by what has actually happened to it. `gross` answers "what was agreed"; read as
    # "what came in" it overstates by every sale still inside its verification window — and
    # that is exactly how a tile labelled with a currency symbol gets read.
    #
    # Net of corrections (**B19**, `ledger.net_sql`): *received* is what the buyer paid, and a
    # credit that differs from its receipt — or the operator's own correction — is part of that.
    def _money(*clauses) -> tuple[int, int]:
        count, cents = session.execute(
            select(
                func.count(Sale.id),
                func.coalesce(func.sum(ledger.net_sql()), 0),
            ).where(*window, *clauses)
        ).one()
        return int(count or 0), int(cents or 0)

    verified_count, verified_cents = _money(_verified())
    pending_count, pending_cents = _money(*_pending())
    blocked_count, blocked_cents = _money(*_blocked())
    rejected_count, rejected_cents = _money(_rejected())
    unpriced_verified = (
        session.scalar(
            select(func.count(Sale.id)).where(
                *window, Sale.price_source == UNSTATED, Sale.verified_at.is_not(None)
            )
        )
        or 0
    )

    return SalesSummaryOut(
        from_=start,
        to=end,
        verified_cents=verified_cents,
        verified_count=verified_count,
        pending_cents=pending_cents,
        pending_count=pending_count,
        blocked_cents=blocked_cents,
        blocked_count=blocked_count,
        rejected_cents=rejected_cents,
        rejected_count=rejected_count,
        unpriced_verified_count=int(unpriced_verified),
        elsewhere_count=int(elsewhere),
        by_account=[SalesByAccountOut(**row) for row in by_account],
        by_source=by_source,
        count=int(total_count or 0),
        gross_cents=int(gross or 0),
        quoted_cents=int(quoted or 0),
        quoted_count=int(quoted_count or 0),
        quoted_paid_cents=int(quoted_paid or 0),
        adjustments_cents=int(adjustments),
        unpriced_count=int(unpriced_total or 0),
        net_cents=int(gross or 0) + int(adjustments),
        net_display=format_cents(int(gross or 0) + int(adjustments)),
        per_buyer=per_buyer,
        per_country=per_country,
        shortfall_count=int(shortfall_count or 0),
        shortfall_cents=int(shortfall_cents or 0),
        overdue_count=int(overdue_count),
        overdue_blocked_count=int(overdue_blocked_count),
        daily=daily,
    )


@router.get("/sales/export.csv")
def export_sales_csv(
    from_: str | None = None,
    to: str | None = None,
    seller: str | None = None,
    reveal: bool = False,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
):
    """Phones are masked unless the operator explicitly asks otherwise, in the buyer's own
    words (``raw_line``) as in the column.

    ``paid_cents`` is the page's *Paid*, so that the column adds up to the page's total: the
    figure booked and its corrections (**B19**), and nothing for a refused sale. It was the
    booked figure alone, for every sale, and came to more than the page; that figure is
    ``booked_cents`` now. ``status`` says which of it is still owed, in the words ``/sales`` takes.

    Leading =, +, - and @ are escaped: the export carries counterparty-authored text and a
    spreadsheet would otherwise treat it as a formula. ``seller`` takes the list's shapes, so
    the file is the rows on the screen (§175): the page shows the accounts the app holds, and
    a download that quietly carried a deleted account's sales too would not be the page.
    """
    import csv
    import io

    from fastapi.responses import StreamingResponse

    start, end = _range(from_, to)
    stmt = (
        select(
            Sale,
            Buyer.key,
            SellerAccount.label,
            SellerAccount.username,
            SellerAccount.phone,
            ledger.net_sql(),
        )
        .join(Buyer, Buyer.id == Sale.buyer_id)
        .outerjoin(Offer, Offer.id == Sale.offer_id)
        .outerjoin(SellerAccount, SellerAccount.id == Offer.seller_account_id)
        .where(Sale.sold_at >= start, Sale.sold_at <= end)
    )
    if seller == "here":
        stmt = stmt.where(reconciliation.earned_here())
    elif seller == "none":
        stmt = stmt.where(reconciliation.earned_by_nobody())
    elif seller:
        stmt = stmt.where(reconciliation.earned_by(seller))
    rows = session.execute(stmt.order_by(Sale.sold_at.desc())).all()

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
            # §175's rule: the download is the rows on the screen. The table names the account
            # a sale went through, so a file that left it out would describe a different window
            # from the one it was downloaded from.
            "sold_by",
            "quoted_cents",
            "paid_cents",
            "price_source",
            "verification_deadline_at",
            "verified_at",
            "blocked_at",
            "source",
            "raw_line",
            # New columns go at the end: a script that reads the file by position still can.
            "status",
            "booked_cents",
            "corrections_cents",
            "rejected_at",
        ]
    )
    for sale, buyer_key, seller_label, seller_username, seller_phone, net_cents in rows:
        corrections_cents = net_cents - sale.price_cents
        # Empty where nobody named a figure, the same way an absent quote is empty. A `0` there
        # would be a figure, and there is none — `price_source` says which. A correction is one.
        booked = "" if sale.price_source == UNSTATED else sale.price_cents
        if sale.rejected_at is not None:
            paid = 0
        elif booked == "" and not corrections_cents:
            paid = ""
        else:
            paid = net_cents
        said = sale.raw_price_line
        writer.writerow(
            [
                sale.sold_at.isoformat(),
                sale.account_phone if reveal else mask(sale.account_phone),
                sale.account_country_iso or "",
                buyer_key,
                safe(sellers.display_name(seller_label, seller_username, seller_phone) or ""),
                sale.quoted_price_cents if sale.quoted_price_cents is not None else "",
                paid,
                sale.price_source,
                sale.verification_deadline_at.isoformat() if sale.verification_deadline_at else "",
                sale.verified_at.isoformat() if sale.verified_at else "",
                sale.blocked_at.isoformat() if sale.blocked_at else "",
                sale.source,
                safe(said if reveal or not said else mask_in(said, sale.account_phone)),
                _status_of(sale),
                booked,
                corrections_cents,
                sale.rejected_at.isoformat() if sale.rejected_at else "",
            ]
        )

    buffer.seek(0)
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": attachment("sales.csv")},
    )


@router.post(
    "/sales/{sale_id}/adjust",
    response_model=dict,
    dependencies=[Depends(require_permission("sales.manage"))],
)
def adjust_sale(
    sale_id: int,
    payload: SaleAdjustRequest,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> dict:
    """Correct a sale by adding a signed row (**B19**) — never by editing it.

    ``sale_adjustments`` has existed since P1 and only reconciliation could write to it, so
    an operator who spotted a wrong figure had no way to say so. Revenue is
    ``SUM(price_cents) + SUM(delta_cents)``, and history stays truthful.
    """
    sale = session.get(Sale, sale_id)
    if sale is None:
        raise NotFoundError(f"No sale with id {sale_id}.")
    session.add(
        SaleAdjustment(sale_id=sale_id, delta_cents=payload.delta_cents, reason=payload.reason)
    )
    audit.record(
        session,
        action="sale.adjusted",
        entity_type="sale",
        entity_id=sale_id,
        after={"delta_cents": payload.delta_cents},
        note=payload.reason,
    )
    total = session.scalar(
        select(func.coalesce(func.sum(SaleAdjustment.delta_cents), 0)).where(
            SaleAdjustment.sale_id == sale_id
        )
    )
    return {
        "sale_id": sale_id,
        "delta_cents": payload.delta_cents,
        "adjustments_cents": int(total or 0),
        "net_cents": sale.price_cents + int(total or 0),
    }


@router.post(
    "/sales/{sale_id}/verify",
    response_model=dict,
    dependencies=[Depends(require_permission("sales.manage"))],
)
def verify_sale(
    sale_id: int,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> dict:
    """Mark that the buyer's credit was observed (**B18**).

    Reconciliation sets this from the buyer's own confirming message. This is the manual
    counterpart, for money confirmed by looking at the buyer's balance rather than by
    pasting a message.

    The counterpart in full: money seen to land overrules a refusal read before it, as the
    buyer's own credit does (`reconciliation._finalize_sale`), so a sale is never left
    verified **and** refused. What was overruled is on the audit line.

    **All of the refusal**, through the credit's own step (`refusals.overrule`, the review of
    the merge of 2026-11-18, finding 2): this cleared ``rejected_at`` and nothing else, so the
    offer still read *rejected* at $0 and a number handed back as spam stayed set aside as
    frozen. Now the offer reads *sold* at what the sale is worth, the number the refusal set
    aside is sold, and the run that offered it is counted again.
    """
    from ...services import selling

    sale = session.get(Sale, sale_id)
    if sale is None:
        raise NotFoundError(f"No sale with id {sale_id}.")
    refused_at = sale.rejected_at
    sale.verified_at = sale.verified_at or utcnow()
    if refusals.overrule(session, sale, actor=_ or "operator"):
        # The offer's verdict moved, so the run that made it is told — as a buyer's late
        # credit tells it (`selling.follow_late_verdicts`, from the record pass).
        selling.follow_late_verdicts(session, [sale.offer_id])
    audit.record(
        session,
        action="sale.verified",
        entity_type="sale",
        entity_id=sale_id,
        before={"rejected_at": refused_at.isoformat() if refused_at else None},
        after={"verified_at": sale.verified_at.isoformat()},
    )
    return {"sale_id": sale_id, "verified_at": sale.verified_at}


@router.post(
    "/sales/{sale_id}/unverify",
    response_model=dict,
    dependencies=[Depends(require_permission("sales.manage"))],
)
def unverify_sale(
    sale_id: int,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> dict:
    """Put a sale back to pending — the mirror of ``/verify``, for when it was marked in error.

    Marking money confirmed is a claim about the buyer's balance, and the only way to withdraw
    one was the database. Reconciliation may set ``verified_at`` again from the buyer's own
    message, which is correct: this clears what a *person* asserted, not what a buyer said.

    It does **not** mean the buyer refused — that is ``rejected_at``, a different fact with a
    different cause, and nothing here should be able to write it by looking like an undo.
    """
    sale = session.get(Sale, sale_id)
    if sale is None:
        raise NotFoundError(f"No sale with id {sale_id}.")
    before = sale.verified_at
    sale.verified_at = None
    audit.record(
        session,
        action="sale.unverified",
        entity_type="sale",
        entity_id=sale_id,
        before={"verified_at": before.isoformat() if before else None},
        after={"verified_at": None},
    )
    return {"sale_id": sale_id, "verified_at": None}


@router.post(
    "/sales/{sale_id}/refuse",
    response_model=SaleRefusalOut,
    dependencies=[Depends(require_permission("sales.manage"))],
)
def refuse_sale(
    sale_id: int,
    payload: SaleRefuseRequest,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_a_persons_word),
) -> SaleRefusalOut:
    """A person marks a sale refused (**D142**, the owner, 2026-11-18).

    The bell's notice for money past the buyer's window said *"mark them refused"*, and nothing
    could. This writes ``rejected_at`` through `refusals.refuse_by_hand` — the buyer's own
    refusal's step — so every figure reads it as a refusal, and **D140** no longer holds the
    number back for it. The account itself stays where it is: a sold number stays sold, and one
    set aside is released by hand (the review of the merge, 2026-11-18, finding 3 — the page
    said it was free for another buyer). Audited with the reason and the note. A paid sale is
    not refused here (*put it back to waiting first*); a refused one answers as it stands.
    Undone by ``/unrefuse`` or *Mark verified*.

    A person's word, not a program's (`require_a_persons_word`): a key that may correct sales
    still cannot say a buyer refused one.
    """
    sale = session.get(Sale, sale_id)
    if sale is None:
        raise NotFoundError(f"No sale with id {sale_id}.")
    refusals.refuse_by_hand(
        session,
        sale,
        reason=payload.reason,
        note=(payload.note or "").strip() or None,
        actor=principal.username,
    )
    return SaleRefusalOut(sale_id=sale_id, rejected_at=sale.rejected_at, reason=payload.reason)


@router.post(
    "/sales/{sale_id}/unrefuse",
    response_model=SaleRefusalOut,
    dependencies=[Depends(require_permission("sales.manage"))],
)
def unrefuse_sale(
    sale_id: int,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_a_persons_word),
) -> SaleRefusalOut:
    """Take back a refusal a person marked (**D142**) — the buyer's own is not undone here."""
    sale = session.get(Sale, sale_id)
    if sale is None:
        raise NotFoundError(f"No sale with id {sale_id}.")
    refusals.unrefuse_by_hand(session, sale, actor=principal.username)
    return SaleRefusalOut(sale_id=sale_id, rejected_at=sale.rejected_at)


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
        # Whose refusal stands on it: a person's can be taken back on the Sales page (D142),
        # the buyer's own cannot.
        "refused_by_hand": refusals.refused_by_hand(session, sale),
    }
