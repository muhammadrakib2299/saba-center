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
