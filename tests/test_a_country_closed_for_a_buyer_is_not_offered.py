"""The operator can shut a country for one buyer, and nothing reopens it but the operator.

Run 29 on 2026-09-15: four numbers went to TG-LioN and no login code ever reached any of
them — the third German number this buyer has been sent with the same result, on the third
different day. Nothing in the app could say *do not send German numbers to this buyer*: the
`country_capacity` row every reader already honours was the price sync's, and the sync deleted
it the moment the buyer's list said *open*. Delisting the price by hand lasted an hour.

What these tests hold (§242):

* **closing refuses at the door** — the pre-flight stops with *you closed DE for this buyer*,
  the eligibility check skips with its own kind, and neither spends the number (**B6**);
* **the price sync cannot reopen it** — an *open* list leaves the row, a *Full* list gives it
  no reopen date, and the sync's own *Full* keeps reopening exactly as before;
* **opening puts it back**, and readiness names the hand that closed it.
"""

from __future__ import annotations

from app.server.domain.price_parsers import PriceQuote
from app.server.domain.states import Capacity, Verdict
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import BuyerCountryPrice, CountryCapacity
from app.server.services import buyers as buyers_service
from app.server.services import inventory, pricing, readiness, selling
from tests.conftest import SELL_PHONE

ISO = "es"


def _close(session, note: str = "no login code has ever reached a Spanish number here"):
    return buyers_service.close_country(session, "tglion", ISO, note=note, actor="rakib06")


def _quote(capacity: Capacity) -> PriceQuote:
    return PriceQuote(country_iso=ISO, dial_code="34", price_cents=100, capacity=capacity)


def test_closing_refuses_at_the_door(selling_world) -> None:
    with session_scope() as session:
        row = _close(session)
        assert row.closed_by == CountryCapacity.OPERATOR
        assert row.reopen_after_at is None, "closed until the operator says otherwise"

        buyer = buyers_service.get_buyer(session, "tglion")
        account = inventory.get_account(session, SELL_PHONE)
        check = selling.preflight(session, account, buyer, dry_run=False)
        assert not check.ok
        assert check.verdict is Verdict.COUNTRY_FULL, "not spent with this buyer (B6)"
        assert check.detail == "you closed ES for this buyer"

        taken, skipped = selling.eligible(session, buyer, [SELL_PHONE])
        assert taken == []
        assert [(phone, why.kind, why.text) for phone, why in skipped] == [
            (SELL_PHONE, "country_closed", "you closed ES for TG-LioN | API")
        ]


def test_the_price_sync_cannot_reopen_it(selling_world) -> None:
    with session_scope() as session:
        _close(session)
        buyer = buyers_service.get_buyer(session, "tglion")
        report = pricing.PriceSyncReport(buyer_key="tglion")

        pricing._upsert(session, buyer, _quote(Capacity.OPEN), "command", report)
        row = session.get(CountryCapacity, (buyer.id, ISO))
        assert row is not None and row.closed_by == CountryCapacity.OPERATOR

        pricing._upsert(session, buyer, _quote(Capacity.FULL), "command", report)
        row = session.get(CountryCapacity, (buyer.id, ISO))
        assert row is not None and row.reopen_after_at is None, "no reopen date for a close"


def test_the_syncs_own_full_reopens_as_before(selling_world) -> None:
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, "tglion")
        report = pricing.PriceSyncReport(buyer_key="tglion")

        pricing._upsert(session, buyer, _quote(Capacity.FULL), "command", report)
        row = session.get(CountryCapacity, (buyer.id, ISO))
        assert row is not None and row.closed_by is None and row.reopen_after_at is not None

        pricing._upsert(session, buyer, _quote(Capacity.OPEN), "command", report)
        session.flush()  # the delete is pending until then, as it is in the sync itself
        assert session.get(CountryCapacity, (buyer.id, ISO)) is None


def test_opening_puts_it_back(selling_world) -> None:
    with session_scope() as session:
        _close(session)
        buyers_service.open_country(session, "tglion", ISO, actor="rakib06")
        buyer = buyers_service.get_buyer(session, "tglion")
        assert session.get(CountryCapacity, (buyer.id, ISO)) is None

        taken, skipped = selling.eligible(session, buyer, [SELL_PHONE])
        assert [account.phone for account in taken] == [SELL_PHONE]
        assert skipped == []


def test_readiness_names_the_hand_that_closed_it(selling_world) -> None:
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, "tglion")
        session.add(
            BuyerCountryPrice(
                buyer_id=buyer.id, country_iso=ISO, price_cents=90, observed_at=utcnow()
            )
        )
        session.flush()
        account = inventory.get_account(session, SELL_PHONE)

        wanted = next(c for c in readiness.for_account(session, account).checks if c.key == "buyer")
        assert wanted.ok and wanted.detail.startswith("TG-LioN | API pays 90c")

        _close(session)
        shut = next(c for c in readiness.for_account(session, account).checks if c.key == "buyer")
        assert not shut.ok
        assert shut.detail == "closed by you for TG-LioN | API"
