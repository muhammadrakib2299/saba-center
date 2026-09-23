"""A buyer's own prefix rule is read, stored and enforced before the number goes over.

A mini-app buyer publishes ``require_phone_prefix`` beside every price, and it is **not
always the dial code**: `docs/capture/newone-miniapp.md` records Kazakhstan listed under
``+7`` and accepting only ``+77``, with four countries differing (BM, DO, KZ, VG). The field
was parsed into `Order` from the first read and then dropped on the way to the price table,
so routing matched a number to a price **on the country alone**.

That is the one pre-flight this project could not afford to skip: for NewOne a refusal is not
a free *no*. Their own sell screen says it — *"Rejected accounts are deleted right away and
can't be returned."* — so a number sent under a country whose prefix rule it does not meet
costs the account, not the offer.

The rule is free to check and can only ever refuse what the buyer would refuse anyway, so it
is a stop at pre-flight (**B14**): no message, no submission, an aborted row that **B6** does
not count against the number.
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select

from app.server.domain.price_parsers import Capacity, PriceQuote
from app.server.domain.states import Availability, Liveness, Verdict
from app.server.infra.db import session_scope
from app.server.infra.models import Account, BuyerCountryPrice
from app.server.services import buyers as buyers_service
from app.server.services import inventory, pricing, selling
from app.server.services.importing import Importer
from tests.conftest import make_pair

#: +7 701 … — a Kazakh number, which is what the buyer's ``+77`` rule is written for.
KZ_OK = "77015550123"
#: +7 9… — Russia's range inside the same dial code. A country read that lands this on `kz`
#: matches the KZ price and is submitted to a buyer that refuses `+79`.
KZ_WRONG = "79151550123"


def _price(session, buyer, *, required_prefix: str) -> None:
    pricing.ingest_quotes(
        session,
        buyer,
        [
            PriceQuote(
                country_iso="kz",
                dial_code="+7",
                price_cents=120,
                capacity=Capacity.OPEN,
                qty_wanted=50,
                required_prefix=required_prefix,
                raw="KZ +7 $1.20 capacity 50",
            )
        ],
        source="orders",
    )


def _account(session, phone: str) -> Account:
    account = inventory.get_account(session, phone)
    account.country_iso = "kz"
    inventory.record_verification(
        session,
        account,
        liveness=Liveness.ALIVE,
        availability=Availability.SELLABLE,
        result="alive",
    )
    return account


def test_the_buyers_prefix_rule_is_stored_with_the_price(data_dir: Path) -> None:
    """``require_phone_prefix`` survives the trip from the order book to the price row."""
    with session_scope() as session:
        buyers_service.seed_buyers(session)
        buyer = buyers_service.get_buyer(session, "newone")
        _price(session, buyer, required_prefix="+77")

    with session_scope() as session:
        row = session.scalar(select(BuyerCountryPrice).where(BuyerCountryPrice.country_iso == "kz"))
        assert row is not None
        assert row.dial_code == "+7"
        assert row.required_prefix == "+77", "the rule is the buyer's, not the dial code"


def test_a_number_that_misses_the_prefix_is_refused_for_free(
    data_dir: Path, tmp_path: Path
) -> None:
    """The stop happens at pre-flight, before a byte, and it names the rule."""
    source = tmp_path / "delivery"
    make_pair(source, KZ_WRONG)
    Importer().run(source)

    with session_scope() as session:
        buyers_service.seed_buyers(session)
        buyer = buyers_service.get_buyer(session, "newone")
        _price(session, buyer, required_prefix="+77")
        account = _account(session, KZ_WRONG)

        check = selling.preflight(session, account, buyer, dry_run=False)

    assert not check.ok
    # Not `country_full` — the country is open and the price is real; this one number is
    # simply not one this buyer takes. And not `skipped_already_tried`, which would spend
    # the number's one chance at this buyer (**B6**) on an offer that never happened.
    assert check.verdict is Verdict.FAILED
    assert "+77" in (check.detail or ""), check.detail


def test_a_number_that_meets_the_prefix_passes(data_dir: Path, tmp_path: Path) -> None:
    """The guard refuses only what the buyer would refuse — the right number goes through."""
    source = tmp_path / "delivery"
    make_pair(source, KZ_OK)
    Importer().run(source)

    with session_scope() as session:
        buyers_service.seed_buyers(session)
        buyer = buyers_service.get_buyer(session, "newone")
        _price(session, buyer, required_prefix="+77")
        account = _account(session, KZ_OK)

        check = selling.preflight(session, account, buyer, dry_run=False)

    assert check.ok, check.detail


def test_a_buyer_that_publishes_no_prefix_rule_stops_nothing(
    data_dir: Path, tmp_path: Path
) -> None:
    """The three chat buyers publish prose, not rules. A blank is *no rule*, never a block."""
    source = tmp_path / "delivery"
    make_pair(source, KZ_WRONG)
    Importer().run(source)

    with session_scope() as session:
        buyers_service.seed_buyers(session)
        buyer = buyers_service.get_buyer(session, "newone")
        _price(session, buyer, required_prefix="")
        account = _account(session, KZ_WRONG)

        check = selling.preflight(session, account, buyer, dry_run=False)

    assert check.ok, check.detail


def test_a_rule_sent_without_its_plus_still_means_the_same_thing(
    data_dir: Path, tmp_path: Path
) -> None:
    """A false stop would quietly close a whole country, so the comparison is normalised.

    Every rule read from this buyer so far carries its ``+``. One that did not would match
    no number at all and refuse every account in the country — the opposite mistake, and a
    more expensive one, because nothing would look broken.
    """
    source = tmp_path / "delivery"
    make_pair(source, KZ_OK)
    Importer().run(source)

    with session_scope() as session:
        buyers_service.seed_buyers(session)
        buyer = buyers_service.get_buyer(session, "newone")
        _price(session, buyer, required_prefix="77")
        account = _account(session, KZ_OK)

        ok = selling.preflight(session, account, buyer, dry_run=False)
    assert ok.ok, ok.detail

    source2 = tmp_path / "delivery2"
    make_pair(source2, KZ_WRONG)
    Importer().run(source2)

    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, "newone")
        account = _account(session, KZ_WRONG)
        bad = selling.preflight(session, account, buyer, dry_run=False)
    assert not bad.ok, "and it still refuses the number the buyer would refuse"
