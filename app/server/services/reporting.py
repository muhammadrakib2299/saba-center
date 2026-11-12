"""The numbers a decision hangs on.

Two of these did not exist before: how fast stock rots, and where the login code never
arrives. The predecessor could produce neither, and both change what is worth buying.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from ..domain.states import AccountEventKind, Availability, Liveness, OfferState, Verdict
from ..infra.db import utcnow
from ..infra.models import Account, AccountEvent, Offer, Sale, SaleAdjustment


def decay(session: Session, *, days: int = 30) -> dict:
    """How fast inventory dies (**M9**, **N6**).

    It needs a baseline before it means anything, so it reports what it has and says so
    rather than presenting three data points as a trend.
    """
    since = utcnow() - timedelta(days=days)
    window = (AccountEvent.kind == AccountEventKind.VERIFIED, AccountEvent.at >= since)
    died = case((AccountEvent.to_state == Availability.QUARANTINED.value, 1), else_=0)

    # Two aggregates. This used to load every event in the window as an object and then ask for
    # each one's account with a `session.get` of its own — with the verify sweep twice a day over
    # four figures of stock, tens of thousands of rows and a query per event (`docs/TODO.md`,
    # the whole-project read, finding 6).
    checks, deaths = session.execute(
        select(func.count(AccountEvent.id), func.coalesce(func.sum(died), 0)).where(*window)
    ).one()
    checks, deaths = int(checks or 0), int(deaths or 0)

    by_country: dict[str, dict[str, int]] = {
        iso: {"checks": int(count), "deaths": int(dead or 0)}
        for iso, count, dead in session.execute(
            select(Account.country_iso, func.count(AccountEvent.id), func.sum(died))
            .join(Account, Account.id == AccountEvent.account_id)
            .where(*window, Account.country_iso.is_not(None), Account.country_iso != "")
            .group_by(Account.country_iso)
            # Ties in the sort below keep this order, so the answer does not depend on how the
            # database happened to hand the groups back.
            .order_by(Account.country_iso)
        ).all()
    }

    return {
        "window_days": days,
        "checks": checks,
        "deaths": deaths,
        "death_rate": round(deaths / checks, 4) if checks else None,
        "by_country": [
            {
                "country": iso,
                "checks": row["checks"],
                "deaths": row["deaths"],
                "death_rate": round(row["deaths"] / row["checks"], 4) if row["checks"] else None,
            }
            for iso, row in sorted(by_country.items(), key=lambda kv: -kv[1]["deaths"])
        ],
        "note": (
            "A baseline needs a few sweeps before this means anything."
            if checks < 20
            else "Any doubling is a signal to sell sooner."
        ),
    }


def otp_success(session: Session) -> list[dict]:
    """Where the login code never arrives (**R3**).

    A country that keeps failing points at a broken activation route or a dead exit, not at
    bad luck.

    **The codes are counted with a ``case``, never by summing the column.** ``otp_received`` is
    a Boolean, and SQLAlchemy types the sum of a Boolean as a Boolean: the database answered
    ``6`` and the column's own converter handed back ``True``, which is one. Until 2026-11-12
    every country with a code arrived was reported as *one* arrived and its rate as
    ``1 / asked`` — a country looked worse the more it was asked — and nothing caught it,
    because no screen read this report and no test did.
    """
    arrived = case((Offer.otp_received.is_(True), 1), else_=0)
    rows = session.execute(
        select(
            Account.country_iso,
            func.count(Offer.id),
            func.coalesce(func.sum(arrived), 0),
        )
        .join(Account, Account.id == Offer.account_id)
        .where(Offer.otp_attempts > 0)
        .group_by(Account.country_iso)
        # The same order every time, whatever the database hands back.
        .order_by(Account.country_iso)
    ).all()
    return [
        {
            "country": iso or "??",
            "offers": int(total or 0),
            "received": int(received or 0),
            "rate": round(int(received or 0) / total, 4) if total else None,
        }
        for iso, total, received in rows
    ]


def _adjustments_since(session: Session, since, scope=None, *, verified_only: bool = False) -> int:
    """Signed total of the corrections against sales in a window (**B19**).

    Everything the dashboard reports as money has to agree with `/sales/summary`, which has
    always netted these off. It did not, so a correction the operator recorded on the Sales
    screen left the dashboard still quoting the buyer's original figure.

    Only the sales the total it feeds actually counts: never a refused sale's corrections
    (its price is left out, so its corrections must be too), and for the *received* figure
    only the sales the buyer has confirmed — a correction on a sale still in its window
    used to land in "Received today" while the sale itself did not.
    """
    stmt = (
        select(func.coalesce(func.sum(SaleAdjustment.delta_cents), 0))
        .join(Sale, Sale.id == SaleAdjustment.sale_id)
        .where(Sale.sold_at >= since, Sale.rejected_at.is_(None))
    )
    if verified_only:
        stmt = stmt.where(Sale.verified_at.is_not(None))
    # A correction belongs to the same account as the sale it corrects, so it is narrowed
    # with it — otherwise a scoped tile would net off adjustments made against somebody
    # else's sales (§199).
    if scope is not None:
        stmt = stmt.where(scope)
    return int(session.scalar(stmt) or 0)


def dashboard(session: Session, *, tz_offset_minutes: int = 0, seller: str = "") -> dict:
    """What the operator should see before deciding what to do next.

    ``tz_offset_minutes`` is the browser's own offset from UTC — the number of minutes to
    *add* to UTC to reach the operator's wall clock (Dhaka is +360). It decides where *today*
    begins.

    **"Today" used to mean "the last 24 hours", and the tile said today.** At 17:50 on the
    operator's clock the rolling window reached back to 17:50 the previous evening, so five
    sales made between 21:30 and 23:18 the night before were counted in *Sold today* — 42
    instead of 37, and *Received today* $29.20 instead of $24.70. It grew worse as the day
    went on: at eleven at night the tile carried most of a second day. A rolling window is a
    fine thing to measure, but it is not what the word *today* promises, and the two were
    never going to agree.

    The same applies to *this week*, which was seven times twenty-four hours and is now seven
    calendar days ending tonight.

    ``seller`` scopes the money exactly as the Sales page scopes it: a phone narrows to one
    connected account, ``here`` is every account the app still holds, and empty is every sale
    on the books.

    **It was always the last of those, and said so nowhere.** The revenue chart three inches
    below asked for ``here`` (§175), so the two agreed only while every account still existed.
    On 2026-09-08 the operator deleted one, 809 of 941 sales stopped being traceable to
    anything, and one screen reported **$566.17** in its tiles and **$85.28** in that chart's
    own hint — seven times apart, for the same thirty days, neither labelled. The screen now
    follows the account it is selling through, which is what the Sales page it links to has
    opened on since §175.
    """
    from .reconciliation import earned_by, earned_here

    #: Every money figure below carries this, so the tiles cannot describe a different
    #: population from the page they link to.
    scope = earned_here() if seller == "here" else earned_by(seller) if seller else None
    money_scope = () if scope is None else (scope,)

    shift = timedelta(minutes=tz_offset_minutes)
    # Midnight where the operator is, expressed back in UTC — which is what the column holds.
    local_now = utcnow() + shift
    day_ago = local_now.replace(hour=0, minute=0, second=0, microsecond=0) - shift
    week_ago = day_ago - timedelta(days=6)

    # Sold, and of that what the buyer has actually confirmed.
    #
    # A refused sale is excluded from both, and from the count beside them. `rejected_at` is
    # written the moment a buyer takes an account back (D62), and these sums read it now --
    # they used to filter on `sold_at` alone, so *Earned today* and `sold_today` carried money
    # that had already been given back. `/sales/summary` has always excluded them, which is
    # precisely why the tile and the page it links to disagreed.
    #
    # `earned_*` sums every sale in the window whatever has happened to it since, which is
    # *what was agreed*. On a tile called "Earned today" that reads as money in hand, and the
    # difference is every sale still inside its verification window — refusable, and at this
    # end of the day usually most of them. Both figures are returned: the old one keeps its
    # meaning and its name, and the honest one sits beside it.
    sold_today, earned_today, verified_today = session.execute(
        select(
            func.count(Sale.id),
            func.coalesce(func.sum(Sale.price_cents), 0),
            func.coalesce(
                func.sum(case((Sale.verified_at.is_not(None), Sale.price_cents), else_=0)), 0
            ),
        ).where(Sale.sold_at >= day_ago, Sale.rejected_at.is_(None), *money_scope)
    ).one()
    earned_today = int(earned_today or 0) + _adjustments_since(session, day_ago, scope)
    verified_today = int(verified_today or 0) + _adjustments_since(
        session, day_ago, scope, verified_only=True
    )
    sold_week, earned_week, verified_week = session.execute(
        select(
            func.count(Sale.id),
            func.coalesce(func.sum(Sale.price_cents), 0),
            func.coalesce(
                func.sum(case((Sale.verified_at.is_not(None), Sale.price_cents), else_=0)), 0
            ),
        ).where(Sale.sold_at >= week_ago, Sale.rejected_at.is_(None), *money_scope)
    ).one()
    earned_week = int(earned_week or 0) + _adjustments_since(session, week_ago, scope)
    verified_week = int(verified_week or 0) + _adjustments_since(
        session, week_ago, scope, verified_only=True
    )

    unreviewed = (
        session.scalar(
            select(func.count(Offer.id)).where(
                Offer.verdict == Verdict.UNKNOWN,
                Offer.reviewed_at.is_(None),
                # A receipt reads `unknown` by design (D29); it is not an unread reply.
                Offer.handover_ack_at.is_(None),
            )
        )
        or 0
    )
    needs_attention = (
        session.scalar(
            select(func.count(Offer.id)).where(Offer.state == OfferState.NEEDS_ATTENTION)
        )
        or 0
    )
    outstanding = (
        session.scalar(
            select(
                func.coalesce(
                    func.sum(
                        Sale.price_cents
                        + select(func.coalesce(func.sum(SaleAdjustment.delta_cents), 0))
                        .where(SaleAdjustment.sale_id == Sale.id)
                        .scalar_subquery()
                    ),
                    0,
                )
            ).where(Sale.verified_at.is_(None), Sale.rejected_at.is_(None), *money_scope)
        )
        or 0
    )

    return {
        "sold_today": int(sold_today or 0),
        "earned_today_cents": int(earned_today or 0),
        "verified_today_cents": int(verified_today or 0),
        "sold_week": int(sold_week or 0),
        "earned_week_cents": int(earned_week or 0),
        "verified_week_cents": int(verified_week or 0),
        "unreviewed_unknowns": unreviewed,
        "needs_attention": needs_attention,
        "unverified_money_cents": int(outstanding),
        "alive": session.scalar(
            select(func.count(Account.id)).where(Account.liveness == Liveness.ALIVE)
        )
        or 0,
    }
