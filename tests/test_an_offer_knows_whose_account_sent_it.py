"""An offer records which connected account sent it, and two screens depend on it.

`offers.seller_account_id` was read by two features and written by neither selling path. On the
operator's machine all 856 offers had it NULL, and both readers were a silent zero:

* `reconciliation.earned_here()` selects sales whose offer names a seller this app still holds.
  It backs the Sales page's **This account** scope, which is the default — so the page opened on
  *0 sales · $0.00* over a database holding 659 sales worth $374.54, including one made through
  the connected account twenty minutes earlier. That is the "Sales page is empty" report.
* The Buyers page's `sales_count_here` / `revenue_cents_here` / `offers_count_here`, which exist
  to keep this account's trading apart from a deleted account's and reported 0 for both.

The run always knew: `SellRun.seller_account_id` is set from the resolved seller. The offer
beside it did not copy it. These tests pin that it does, that `earned_here()` then sees it, and
that a hand sale — where the app is genuinely not in the conversation — is left alone rather
than guessed at.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.server.domain.states import Availability, Liveness
from app.server.infra.db import session_scope
from app.server.infra.models import Offer, Sale, SellerAccount, SellRun
from app.server.services import buyers as buyers_service
from app.server.services import inventory, manual_sales, reconciliation, selling
from tests.conftest import SELL_PHONE, script


def _seller(session) -> SellerAccount:
    return session.scalars(select(SellerAccount)).first()


@pytest.mark.asyncio
async def test_a_run_writes_the_seller_onto_every_offer_it_makes(selling_world) -> None:
    script(selling_world, "🎉 Congrats +34600333214 Add 1$")
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, "tglion")
        selling.seed_markers(session, buyer)

    await selling.run_offers(buyer_key="tglion", phones=[SELL_PHONE], dry_run=True)

    with session_scope() as session:
        seller = _seller(session)
        offers = list(session.scalars(select(Offer)))
        assert offers, "the run made no offer, so this proves nothing"
        for offer in offers:
            assert offer.seller_account_id == seller.id

        # And it agrees with the run row, which is where the value comes from.
        run = session.scalars(select(SellRun)).first()
        assert run is not None and run.seller_account_id == seller.id


@pytest.mark.asyncio
async def test_earned_here_then_actually_matches(selling_world) -> None:
    """The predicate behind the Sales page's default scope, end to end.

    Before the fix this returned nothing for every sale ever made, which is the whole bug.
    """
    script(selling_world, "🎉 Congrats +34600333214 Add 1$")
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, "tglion")
        selling.seed_markers(session, buyer)
        buyer.live_runs_enabled = True
        session.flush()

    await selling.run_offers(buyer_key="tglion", phones=[SELL_PHONE], dry_run=True)

    # A dry run books no sale, so write the sale the way the ledger does and check the join.
    with session_scope() as session:
        offer = session.scalars(select(Offer)).first()
        assert offer is not None
        buyer = buyers_service.get_buyer(session, "tglion")
        session.add(
            Sale(
                account_phone=SELL_PHONE,
                buyer_id=buyer.id,
                offer_id=offer.id,
                price_cents=100,
                price_source="marker",
            )
        )
        session.flush()

        here = list(session.scalars(select(Sale).where(reconciliation.earned_here())))
        assert len(here) == 1, "the sale is attributed to the account that made it"

    # And a seller this app no longer holds stops counting as "here" — the other half of what
    # the scope means, and the reason the operator's history vanished after a swap.
    with session_scope() as session:
        offer = session.scalars(select(Offer)).first()
        assert offer is not None
        offer.seller_account_id = 9999  # an id no seller_accounts row has
        session.flush()
        assert not list(session.scalars(select(Sale).where(reconciliation.earned_here())))


def test_a_hand_sale_is_left_unattributed_rather_than_guessed(selling_world) -> None:
    """The app is not in that conversation, so it does not claim to know who had it.

    The operator pastes the number into the buyer's chat themselves. Attribution comes later
    from `reconcile_from_record`, which reads the confirmation out of a particular account's
    history and passes the id it actually found.
    """
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        inventory.record_verification(
            session,
            account,
            liveness=Liveness.ALIVE,
            availability=Availability.SELLABLE,
            result="alive",
        )

    with session_scope() as session:
        manual_sales.preview(session, SELL_PHONE, "tglion", sign_out=False)

    with session_scope() as session:
        for offer in session.scalars(select(Offer)):
            assert offer.seller_account_id is None, (
                "a hand sale has no observed seller; recording one would be an invention"
            )


def test_reconciliation_still_attributes_what_it_reads(selling_world) -> None:
    """The path that *does* know keeps working, and fills in a NULL rather than overwriting."""
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, "tglion")
        seller = _seller(session)
        reconciliation.ingest(
            session,
            buyer,
            ["🎉 Congrats +34600333214 Add 1$"],
            source="buyer_history",
            seller_account_id=seller.id,
        )
        session.flush()

        offers = list(session.scalars(select(Offer)))
        assert offers and all(o.seller_account_id == seller.id for o in offers)
