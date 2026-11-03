"""``GET /prices`` lists what a run can route to, like every other price read.

It returned delisted countries as live quotes while ``/prices/best``, ``quotes_for`` and the
run pre-flight all leave them out: the matrix called a buyer "best" at a price it no longer
publishes and valued the stock on it, and the run plan sent the country elsewhere.
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.server.api.routes.selling import list_prices
from app.server.domain.states import Transport
from app.server.infra.db import utcnow
from app.server.infra.models import Base, Buyer, BuyerCountryPrice


@pytest.fixture
def session():
    temp_dir = tempfile.mkdtemp(prefix="tgsell_prices_test_")
    engine = create_engine(f"sqlite:///{(Path(temp_dir) / 'test.db').as_posix()}")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        yield session
    finally:
        session.close()
        shutil.rmtree(temp_dir, ignore_errors=True)


def test_a_delisted_country_is_left_out_unless_asked_for(session) -> None:
    buyer = Buyer(
        key="tglion",
        display_name="TG-Lion",
        bot_handle="tglion_bot",
        active=True,
        transport=Transport.BOT_CHAT,
    )
    session.add(buyer)
    session.flush()
    session.add_all(
        [
            BuyerCountryPrice(
                buyer_id=buyer.id, country_iso="mx", price_cents=45, observed_at=utcnow()
            ),
            BuyerCountryPrice(
                buyer_id=buyer.id,
                country_iso="uz",
                price_cents=40,
                observed_at=utcnow(),
                delisted_at=utcnow(),
            ),
        ]
    )
    session.commit()

    live = list_prices(buyer=None, include_delisted=False, session=session, _="operator")
    assert [row.country_iso for row in live] == ["mx"]
    assert live[0].delisted_at is None

    everything = list_prices(buyer=None, include_delisted=True, session=session, _="operator")
    assert [row.country_iso for row in everything] == ["mx", "uz"]
    assert everything[1].delisted_at is not None
