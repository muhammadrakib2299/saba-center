"""A money tile nets off the corrections of the sales it counts, and no others.

*Received today* summed every correction in the window — on pending and refused sales too —
so a correction on a sale still inside its verification window landed in "received" while
the sale did not, and a refused sale's correction moved the total while its price was left
out. ``/sales/summary`` has always netted per sale; the dashboard now agrees with it.

The clock is fixed at noon. It used to be the wall clock, with each sale made five minutes
before the test ran — so in the first five minutes after midnight UTC every sale fell into
*yesterday* and the test failed (seen 2026-11-09 at 00:04, green again at 00:11).
"""

from __future__ import annotations

import shutil
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.server.domain.states import Transport
from app.server.infra.models import Base, Buyer, Sale, SaleAdjustment
from app.server.services import reporting


@pytest.fixture
def db(monkeypatch):
    temp_dir = tempfile.mkdtemp(prefix="tgsell_dashboard_test_")
    engine = create_engine(
        f"sqlite:///{(Path(temp_dir) / 'test.db').as_posix()}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr("app.server.infra.db._engine", engine)
    monkeypatch.setattr("app.server.infra.db._SessionFactory", factory)
    yield factory
    shutil.rmtree(temp_dir, ignore_errors=True)


#: The dashboard's clock for this test: mid-day, so "today" can never be the day before.
NOON = datetime(2026, 11, 9, 12, 0, tzinfo=UTC)


def _sale(session, buyer_id: int, phone: str, cents: int, **when) -> Sale:
    sale = Sale(
        buyer_id=buyer_id,
        account_phone=phone,
        price_cents=cents,
        sold_at=NOON - timedelta(minutes=5),
        **when,
    )
    session.add(sale)
    session.flush()
    return sale


def test_received_and_earned_each_count_their_own_corrections(db, monkeypatch) -> None:
    now = NOON
    monkeypatch.setattr(reporting, "utcnow", lambda: NOON)
    with db() as session:
        buyer = Buyer(
            key="tglion",
            display_name="TG-Lion",
            bot_handle="tglion_bot",
            active=True,
            transport=Transport.BOT_CHAT,
        )
        session.add(buyer)
        session.flush()
        verified = _sale(session, buyer.id, "5215550000001", 60, verified_at=now)
        pending = _sale(session, buyer.id, "5215550000002", 60)
        refused = _sale(session, buyer.id, "5215550000003", 60, rejected_at=now)
        session.add_all(
            [
                SaleAdjustment(sale_id=verified.id, delta_cents=40, reason="credit was higher"),
                SaleAdjustment(sale_id=pending.id, delta_cents=30, reason="quote corrected"),
                SaleAdjustment(sale_id=refused.id, delta_cents=-60, reason="given back"),
            ]
        )
        session.commit()

        board = reporting.dashboard(session, tz_offset_minutes=0)

    # Received: the verified sale net of its own correction, and nothing of the other two.
    assert board["verified_today_cents"] == 100
    # Earned (agreed): the two sales not refused, each net of its own correction.
    assert board["earned_today_cents"] == 60 + 40 + 60 + 30


def test_the_sales_page_counts_a_refused_sale_as_no_money_and_nets_every_breakdown(db) -> None:
    """The Sales page's money, the same rule as the Dashboard's (the money audit, 2026-11-18).

    ``/sales/summary`` built ``gross``, ``net``, ``daily``, ``per_buyer`` and ``per_country``
    over every sale in the window — a refused one included — and the two breakdowns from the
    booked figure alone, so a correction reached the tiles and not the bars beside them.
    """
    from app.server.api.routes import sales as sales_routes

    with db() as session:
        buyer = Buyer(
            key="tglion",
            display_name="TG-Lion",
            bot_handle="tglion_bot",
            active=True,
            transport=Transport.BOT_CHAT,
        )
        session.add(buyer)
        session.flush()
        verified = _sale(
            session, buyer.id, "5215550000001", 60, verified_at=NOON, account_country_iso="mx"
        )
        pending = _sale(session, buyer.id, "5215550000002", 60, account_country_iso="mx")
        refused = _sale(
            session, buyer.id, "5215550000003", 60, rejected_at=NOON, account_country_iso="mx"
        )
        session.add_all(
            [
                SaleAdjustment(sale_id=verified.id, delta_cents=40, reason="credit was higher"),
                SaleAdjustment(sale_id=pending.id, delta_cents=30, reason="quote corrected"),
                SaleAdjustment(sale_id=refused.id, delta_cents=20, reason="before it was refused"),
            ]
        )
        session.commit()

        tiles = sales_routes.summary(from_=None, to=None, seller=None, session=session, _="t")

    # Every sale is still counted as a sale; only the money leaves the refused one out.
    assert tiles.count == 3 and tiles.rejected_count == 1
    assert tiles.gross_cents == 120, "a refused sale is not revenue"
    assert tiles.adjustments_cents == 70
    assert tiles.net_cents == 60 + 40 + 60 + 30
    (by_buyer,) = tiles.per_buyer
    assert (by_buyer["sales"], by_buyer["net_cents"]) == (2, 190)
    (by_country,) = tiles.per_country
    assert (by_country["sales"], by_country["net_cents"]) == (2, 190)
    assert sum(day["net_cents"] for day in tiles.daily) == 190
    assert sum(day["count"] for day in tiles.daily) == 2
