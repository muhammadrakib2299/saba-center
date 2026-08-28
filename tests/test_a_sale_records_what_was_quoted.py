"""A sale with no quote recorded is a sale nobody can check.

Found on the first real sale through this app. The operator sold +44…318 to TG-Lion for
$0.35; TG-Lion's advertised GB rate, 35c, had been read eight minutes earlier and the
Inventory row was showing it as *"Worth $0.35 · TG-LioN | API"*. The sale then stored
`quoted_price_cents = NULL`, because the screen never sent back the number it was displaying.

That is not a cosmetic omission. The Sales page reads an empty quote as nothing to compare
and reports **"every sale paid what was quoted"** — a positive claim resting on no evidence.
A buyer paying under its own advertised rate would produce exactly the same sentence, and
noticing that is most of the reason prices are collected at all (**docs/README**: routing to
the buyer that pays most "is worth more than every other optimisation combined").
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Buyer, BuyerCountryPrice, Sale
from app.server.services import buyers as buyers_service
from app.server.services import manual_sales
from app.server.services.importing import Importer
from tests.conftest import make_pair

PHONE = "2385912118"


@pytest.fixture()
def imported(data_dir: Path, tmp_path: Path):
    source = tmp_path / "delivery"
    make_pair(source, PHONE)
    Importer().run(source)
    # Buyers are seeded at app startup, which a service-level test never runs.
    with session_scope() as session:
        buyers_service.seed_buyers(session)


def _sellable(session):
    """The fixture pair arrives unverified; a sale needs it sellable."""
    from app.server.domain.states import Availability, Liveness
    from app.server.infra.models import Account

    account = session.scalar(session.query(Account).filter_by(phone=PHONE).statement)
    account.liveness = Liveness.ALIVE
    account.availability = Availability.SELLABLE
    return account


def _quote(session, cents: int, *, delisted=None) -> None:
    buyer = session.scalar(session.query(Buyer).filter_by(key="tglion").statement)
    account = _sellable(session)
    session.add(
        BuyerCountryPrice(
            buyer_id=buyer.id,
            country_iso=account.country_iso,
            price_cents=cents,
            observed_at=utcnow(),
            delisted_at=delisted,
        )
    )


def test_the_advertised_price_is_recorded_as_the_quote(imported):
    """The real case: sold at the buyer's own rate, and the rate is kept as evidence."""
    with session_scope() as session:
        _quote(session, 35)

    with session_scope() as session:
        _sellable(session)
        manual_sales.record(session, PHONE, buyer_key="tglion", price_cents=35)

    with session_scope() as session:
        sale = session.scalar(session.query(Sale).statement)
        assert sale.price_cents == 35
        assert sale.quoted_price_cents == 35, "the quote the screen displayed was not kept"


def test_underpayment_becomes_visible(imported):
    """The point of keeping it: 35c advertised, 20c paid, and the difference is on record."""
    with session_scope() as session:
        _quote(session, 35)

    with session_scope() as session:
        _sellable(session)
        manual_sales.record(session, PHONE, buyer_key="tglion", price_cents=20)

    with session_scope() as session:
        sale = session.scalar(session.query(Sale).statement)
        assert sale.quoted_price_cents == 35
        assert sale.price_cents == 20
        assert sale.quoted_price_cents - sale.price_cents == 15


def test_an_explicit_quote_is_never_overwritten(imported):
    """A caller that knows better wins — the lookup is a fallback, not a correction."""
    with session_scope() as session:
        _quote(session, 35)

    with session_scope() as session:
        _sellable(session)
        manual_sales.record(
            session, PHONE, buyer_key="tglion", price_cents=30, quoted_price_cents=40
        )

    with session_scope() as session:
        assert session.scalar(session.query(Sale).statement).quoted_price_cents == 40


def test_a_delisted_country_is_not_a_quote(imported):
    """Delisted means not on offer at any price, so it is not something to have been paid."""
    with session_scope() as session:
        _quote(session, 35, delisted=utcnow())

    with session_scope() as session:
        _sellable(session)
        manual_sales.record(session, PHONE, buyer_key="tglion", price_cents=35)

    with session_scope() as session:
        assert session.scalar(session.query(Sale).statement).quoted_price_cents is None


def test_no_price_for_the_country_records_no_quote(imported):
    """Honest absence. Inventing a quote would be worse than admitting there was none."""
    with session_scope() as session:
        _sellable(session)
        manual_sales.record(session, PHONE, buyer_key="tglion", price_cents=35)

    with session_scope() as session:
        assert session.scalar(session.query(Sale).statement).quoted_price_cents is None
