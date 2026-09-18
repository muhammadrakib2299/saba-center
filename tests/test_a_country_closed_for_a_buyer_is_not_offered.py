"""The operator can shut a country for one buyer, and nothing reopens it but the operator.

Run 29 on 2026-09-15: four numbers went to TG-LioN and no login code ever reached any of
them — the third German number this buyer has been sent with the same result, on the third
different day. Nothing in the app could say *do not send German numbers to this buyer*: the
`country_capacity` row every reader already honours was the price sync's, and the sync deleted
it the moment the buyer's list said *open*. Delisting the price by hand lasted an hour.

What these tests hold (§242):

* **closing refuses at the door** — the pre-flight stops with *you closed DE for this buyer*,
  the eligibility check skips with its own kind, and neither spends the number (**B6**);
* **the price sync cannot reopen it** — an *open* list leaves the close standing, and the
  sync's own *Full* keeps reopening exactly as before;
* **the two facts do not overwrite each other** (§239–§243 review, finding 4): the operator's
  close and the buyer's published *Full* share a row and own different columns, so closing a
  self-healing 24h Full does not make it permanent and *Offer again* does not erase a Full the
  buyer's list still carries;
* **opening puts it back**, and readiness names the hand that closed it.
"""

from __future__ import annotations

from app.server.domain.errors import ValidationError
from app.server.domain.price_parsers import PriceQuote
from app.server.domain.routing import best_buyer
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
        assert row.shut(utcnow()), "an open list does not lift the operator's close"

        pricing._upsert(session, buyer, _quote(Capacity.FULL), "command", report)
        row = session.get(CountryCapacity, (buyer.id, ISO))
        assert row is not None and row.closed_by == CountryCapacity.OPERATOR
        assert row.shut(utcnow())


def test_a_close_does_not_make_the_buyers_own_full_permanent(selling_world) -> None:
    """The buyer publishes a self-healing 24h *Full*; the operator shuts the country too.

    Finding 4. Both facts were written into `last_full_at`/`reopen_after_at`/`note`, so the
    close cleared the reopen date and the buyer's Full — a thing that lifts itself the next
    time their list says open — became permanent, and `pricing._upsert` would then refuse to
    delete the row for good.
    """
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, "tglion")
        report = pricing.PriceSyncReport(buyer_key="tglion")
        pricing._upsert(session, buyer, _quote(Capacity.FULL), "command", report)
        published = session.get(CountryCapacity, (buyer.id, ISO))
        assert published is not None
        reopen = published.reopen_after_at
        assert reopen is not None

        _close(session)
        row = session.get(CountryCapacity, (buyer.id, ISO))
        assert row is not None
        assert row.reopen_after_at == reopen, "the buyer's own clock is untouched"
        assert row.note == "published as Full in the price list", "and so are their words"
        assert row.closed_note == "no login code has ever reached a Spanish number here"


def test_offer_again_does_not_erase_a_full_the_buyer_published(selling_world) -> None:
    """*Offer again* used to `session.delete(row)` whatever else was in it.

    Finding 4, the expensive half: the buyer's list still published DE as Full, the row was
    gone, and `preflight`, `eligible`, `readiness` and `quotes_for` all read the country as
    open — so runs walked numbers into a full country until a later sync happened to write the
    row back, which `_supersedes` can hold off for a good deal longer than the hour it sounds.
    """
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, "tglion")
        report = pricing.PriceSyncReport(buyer_key="tglion")
        pricing._upsert(session, buyer, _quote(Capacity.FULL), "command", report)
        _close(session)

        buyers_service.open_country(session, "tglion", ISO, actor="rakib06")
        row = session.get(CountryCapacity, (buyer.id, ISO))
        assert row is not None, "the buyer's Full is still standing and the row stays"
        assert row.closed_by is None and row.closed_at is None and row.closed_note is None
        assert row.buyer_full(utcnow()), "and it still shuts the country"

        account = inventory.get_account(session, SELL_PHONE)
        check = selling.preflight(session, account, buyer, dry_run=False)
        assert not check.ok and check.detail == "country is full for this buyer"


def test_opening_a_country_validates_the_code(selling_world) -> None:
    """`close_country` checked the iso and `open_country` did not, so a typo answered 200."""
    with session_scope() as session:
        try:
            buyers_service.open_country(session, "tglion", "esp", actor="rakib06")
        except ValidationError as exc:
            assert "esp" in str(exc)
        else:  # pragma: no cover - the assertion is the point
            raise AssertionError("a three-letter code is not a country")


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


def test_the_sell_overview_does_not_print_full_over_your_own_close(selling_world) -> None:
    """Finding 8. The migration named the four readers that honour `country_capacity` — the
    pre-flight, the eligibility check, readiness and **the price matrix** — and §242 taught the
    first three. `quotes_for` kept a bare set, so the price row said *not offered / closed by
    you* and the Sell overview said **Full** for the same buyer × country in the same second;
    and the answer to *Full* is *wait 24h* or *Refresh prices*, neither of which lifts this.
    """
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, "tglion")
        session.add(
            BuyerCountryPrice(
                buyer_id=buyer.id, country_iso=ISO, price_cents=90, observed_at=utcnow()
            )
        )
        session.flush()
        _close(session)

        quote = next(q for q in pricing.quotes_for(session, [ISO])[ISO] if q.buyer_key == "tglion")
        assert quote.capacity is Capacity.FULL, "it is still not offered"
        assert quote.closed_by == CountryCapacity.OPERATOR, "and the overview can say whose"

        best = best_buyer(ISO, [quote])
        assert best.buyer_key is None
        assert best.alternatives[0]["blocked_reason"] == "closed by you"


def test_readiness_names_your_close_even_when_another_buyer_is_full(selling_world) -> None:
    """Finding 13. The detail fell back to *every buyer listing it is full* unless **every**
    buyer was shut by the operator — so with two buyers pricing ES, one closed by hand and one
    publishing Full, the drawer said something false about both and hid the one fact the
    operator could act on. The pre-flight and the eligibility check name their hand correctly
    for the same pair.
    """
    with session_scope() as session:
        for key, cents in (("tglion", 90), ("tg_get2", 85)):
            buyer = buyers_service.get_buyer(session, key)
            session.add(
                BuyerCountryPrice(
                    buyer_id=buyer.id, country_iso=ISO, price_cents=cents, observed_at=utcnow()
                )
            )
        session.flush()

        _close(session)  # tglion, by hand
        report = pricing.PriceSyncReport(buyer_key="tg_get2")
        pricing._upsert(
            session,
            buyers_service.get_buyer(session, "tg_get2"),
            _quote(Capacity.FULL),
            "command",
            report,
        )

        account = inventory.get_account(session, SELL_PHONE)
        shut = next(c for c in readiness.for_account(session, account).checks if c.key == "buyer")
        assert not shut.ok
        assert shut.detail == "closed by you for TG-LioN | API; the other 1 listing it is full"
