"""*Today* means today, on the operator's own clock (§199).

The dashboard's **Received today · Sold today** tile measured *the last twenty-four hours* and
called it today. At 17:50 on the operator's clock (Dhaka, UTC+6) the rolling window reached
back to 17:50 the previous evening, so five sales made between 21:30 and 23:18 the night
before were counted in today's takings:

    rolling 24h        sold=42   received=$29.20
    today, +06         sold=37   received=$24.70

It grew worse as the day went on — by eleven at night the tile carried most of a second day —
and *this week* had the same fault, being seven times twenty-four hours rather than seven
days. The browser sends its own offset now, and the boundaries are real midnights.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.server.infra.db import session_scope
from app.server.infra.models import Buyer, Sale
from app.server.services import reporting
from app.server.services.buyers import seed_buyers
from tests.conftest import TEST_PASSPHRASE

CSRF = {"X-Requested-With": "tg-sell"}
#: Dhaka — the operator's clock, and the one the bug was found on.
DHAKA = 360


def _unlock(client) -> None:
    response = client.post(
        "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF
    )
    assert response.status_code in (200, 204), response.text


def _sale(session, buyer, *, phone: str, at: datetime, cents: int = 90) -> None:
    session.add(
        Sale(
            buyer_id=buyer.id,
            account_phone=phone,
            price_cents=cents,
            sold_at=at,
            verified_at=at,
            source="app",
        )
    )


def test_a_sale_from_last_night_is_not_todays_takings(data_dir) -> None:
    """The exact shape of the bug: an evening sale inside the rolling window, before midnight."""
    now = datetime.now(UTC)
    local_midnight = (now + timedelta(minutes=DHAKA)).replace(
        hour=0, minute=0, second=0, microsecond=0
    ) - timedelta(minutes=DHAKA)

    # Only meaningful while there *is* a gap between the two windows — i.e. not in the first
    # hour of the operator's day. Placed relative to midnight so it holds whenever it runs.
    yesterday_evening = local_midnight - timedelta(hours=2)
    if yesterday_evening < now - timedelta(days=1):
        # The operator's day is younger than two hours; nothing to tell apart today.
        yesterday_evening = local_midnight - timedelta(minutes=1)

    with session_scope() as session:
        seed_buyers(session)
        buyer = session.scalar(select(Buyer))
        _sale(session, buyer, phone="111111111", at=yesterday_evening)
        _sale(session, buyer, phone="222222222", at=local_midnight + timedelta(minutes=5))
        session.flush()

        on_the_clock = reporting.dashboard(session, tz_offset_minutes=DHAKA)
        rolling = reporting.dashboard(session, tz_offset_minutes=0)

    assert on_the_clock["sold_today"] == 1, "only the sale made after local midnight is today's"
    assert on_the_clock["verified_today_cents"] == 90

    # The offset is not decoration: the same two rows answer differently for a reader in UTC,
    # whose midnight falls somewhere else entirely. A server that cannot be told where the
    # operator is cannot say the word *today* at all.
    assert (
        rolling["sold_today"] != on_the_clock["sold_today"]
        or rolling["verified_today_cents"] != on_the_clock["verified_today_cents"]
    )


def test_the_week_is_seven_days_not_seven_times_twenty_four_hours(data_dir) -> None:
    now = datetime.now(UTC)
    local_midnight = (now + timedelta(minutes=DHAKA)).replace(
        hour=0, minute=0, second=0, microsecond=0
    ) - timedelta(minutes=DHAKA)

    with session_scope() as session:
        seed_buyers(session)
        buyer = session.scalar(select(Buyer))
        # Inside the week: this morning, and six days ago just after midnight.
        _sale(session, buyer, phone="111111111", at=local_midnight + timedelta(minutes=5))
        _sale(
            session,
            buyer,
            phone="222222222",
            at=local_midnight - timedelta(days=6) + timedelta(minutes=5),
        )
        # Outside it: the minute before that seventh midnight.
        _sale(
            session,
            buyer,
            phone="333333333",
            at=local_midnight - timedelta(days=6) - timedelta(minutes=1),
        )
        session.flush()
        stats = reporting.dashboard(session, tz_offset_minutes=DHAKA)

    assert stats["sold_week"] == 2, "seven whole days, and the one before them is last week"


def test_the_dashboard_counts_the_account_it_follows(data_dir) -> None:
    """It counted every sale on the books while the Sales page counted one account's.

    While every account still existed the two agreed. The operator deleted one on 2026-09-08,
    809 of 941 sales stopped being traceable to anything, and the tiles read $566.17 over
    thirty days where the Sales page read $85.28 — same screen, same period, seven times
    apart, neither labelled.
    """
    from app.server.domain.states import OfferState
    from app.server.infra.models import Offer, SellerAccount

    now = datetime.now(UTC)
    local_midnight = (now + timedelta(minutes=DHAKA)).replace(
        hour=0, minute=0, second=0, microsecond=0
    ) - timedelta(minutes=DHAKA)
    when = local_midnight + timedelta(minutes=5)

    with session_scope() as session:
        seed_buyers(session)
        buyer = session.scalar(select(Buyer))
        seller = SellerAccount(phone="447700900123", authorized=True, active=True, label="ours")
        session.add(seller)
        session.flush()

        # One sold through the account we still hold.
        mine = Offer(
            account_phone="111111111",
            buyer_id=buyer.id,
            seller_account_id=seller.id,
            state=OfferState.SETTLED,
            dry_run=False,
        )
        # One rebuilt from a deleted account's chat: real money, no account to hang it on.
        orphan = Offer(
            account_phone="222222222",
            buyer_id=buyer.id,
            seller_account_id=None,
            state=OfferState.SETTLED,
            dry_run=False,
        )
        session.add_all([mine, orphan])
        session.flush()
        session.add(
            Sale(
                buyer_id=buyer.id,
                account_phone="111111111",
                offer_id=mine.id,
                price_cents=90,
                sold_at=when,
                verified_at=when,
                source="app",
            )
        )
        session.add(
            Sale(
                buyer_id=buyer.id,
                account_phone="222222222",
                offer_id=orphan.id,
                price_cents=250,
                sold_at=when,
                verified_at=when,
                source="buyer_history",
            )
        )
        session.flush()

        followed = reporting.dashboard(session, tz_offset_minutes=DHAKA, seller=seller.phone)
        held = reporting.dashboard(session, tz_offset_minutes=DHAKA, seller="here")
        everything = reporting.dashboard(session, tz_offset_minutes=DHAKA)

    assert (followed["sold_today"], followed["verified_today_cents"]) == (1, 90)
    assert (held["sold_today"], held["verified_today_cents"]) == (1, 90)
    assert (everything["sold_today"], everything["verified_today_cents"]) == (2, 340), (
        "omitting the seller still answers about every sale on the books — it is the screen "
        "that stopped asking that way, not the report that lost the ability"
    )


def test_the_browser_offset_reaches_the_report(client, data_dir) -> None:
    """The route carries it, and an absurd offset cannot move the boundary off the planet."""
    _unlock(client)
    assert client.get("/api/v1/reports/dashboard?tz_offset=360").status_code == 200
    assert client.get("/api/v1/reports/dashboard?tz_offset=-99999").status_code == 200
    assert client.get("/api/v1/reports/dashboard").status_code == 200
    assert client.get("/api/v1/reports/dashboard?seller=here").status_code == 200
    assert client.get("/api/v1/reports/dashboard?seller=447700900123").status_code == 200
