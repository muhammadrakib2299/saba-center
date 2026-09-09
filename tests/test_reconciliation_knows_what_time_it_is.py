"""Reconciliation reads messages that are months old, and must not apply them to today.

From the 2026-09-07 audit. ``_find_offer`` took the *newest* offer for a ``(buyer, phone)``
pair and ``_find_sale`` the *first* — with no ordering at all, so "first" meant whatever SQLite
handed back — and nothing anywhere compared the message's own timestamp with
``Account.imported_at``.

Three consequences, all of them real the moment a number is re-imported (which this stock does
constantly, because a number Telegram refuses leaves and comes back):

* a ninety-day-old *Congrats* replayed after a re-import marks **fresh** stock sold;
* an old refusal voids a **newer** pending sale;
* and with no unique index on ``(buyer_id, account_phone)`` two sales for one number can exist
  at once, after which a credit finalises the older one and the newer stays pending for ever.

The window matters because the record is read backwards. `sync_seller_history` pages ninety days
on the first read of a chat, so on the day a buyer is connected the app ingests three months of
history in one pass — every one of those messages arriving "now" and describing then.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.server.domain.states import Availability, OfferState
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Buyer, Offer, Sale

PHONE = "66820937389"


def _buyer(session) -> Buyer:
    buyer = session.scalar(select(Buyer).where(Buyer.key == "botstar"))
    if buyer is None:
        buyer = Buyer(
            key="botstar",
            display_name="BOT - STAR",
            bot_handle="@STTAR1_BOT",
            peer_id=7791593059,
            active=True,
        )
        session.add(buyer)
        session.flush()
    return buyer


def _offer(session, buyer, *, when: datetime, price: int) -> Offer:
    row = Offer(
        account_phone=PHONE,
        buyer_id=buyer.id,
        state=OfferState.SETTLED,
        dry_run=False,
        queued_at=when,
        settled_at=when,
        quoted_price_cents=price,
    )
    session.add(row)
    session.flush()
    return row


def test_an_old_credit_is_applied_to_the_offer_of_its_own_time(data_dir) -> None:
    """Two offers for one number — the number was sold, refused, re-imported and sold again.
    A credit dated August belongs to the August offer, not to whichever row is newest."""
    from app.server.services.reconciliation import ingest

    august = datetime(2026, 8, 10, 14, 0, tzinfo=UTC)
    september = datetime(2026, 9, 6, 14, 0, tzinfo=UTC)

    with session_scope() as session:
        buyer = _buyer(session)
        old = _offer(session, buyer, when=august, price=32)
        new = _offer(session, buyer, when=september, price=90)
        old_id, new_id = old.id, new.id

        ingest(
            session,
            buyer,
            [(f"congrats +{PHONE} add 0.32$", august + timedelta(minutes=5))],
        )
        session.flush()
        sale = session.scalars(select(Sale)).one()

    assert sale.offer_id == old_id, "the credit belongs to the offer it was sent about"
    assert sale.offer_id != new_id


def test_a_credit_older_than_the_account_does_not_sell_it(data_dir) -> None:
    """The number came back into stock on 2026-09-06. A *Congrats* from 2026-08-10 is about
    the copy that has already gone, and must not take the fresh one off the shelf."""
    from app.server.services.reconciliation import ingest

    august = datetime(2026, 8, 10, 14, 0, tzinfo=UTC)

    with session_scope() as session:
        buyer = _buyer(session)
        session.add(
            Account(
                phone=PHONE,
                vault_path=f"data/vault/accounts/{PHONE}",
                api_id=6,
                availability=Availability.SELLABLE,
                imported_at=datetime(2026, 9, 6, 9, 0, tzinfo=UTC),
            )
        )
        session.flush()

        ingest(session, buyer, [(f"congrats +{PHONE} add 0.32$", august)])
        session.flush()
        account = session.scalar(select(Account).where(Account.phone == PHONE))

    assert account.availability is Availability.SELLABLE, (
        "stock imported after the message was written must survive it"
    )


def test_a_credit_newer_than_the_account_still_sells_it(data_dir) -> None:
    """The guard must not swallow the ordinary case."""
    from app.server.services.reconciliation import ingest

    with session_scope() as session:
        buyer = _buyer(session)
        session.add(
            Account(
                phone=PHONE,
                vault_path=f"data/vault/accounts/{PHONE}",
                api_id=6,
                availability=Availability.SELLABLE,
                imported_at=utcnow() - timedelta(days=2),
            )
        )
        session.flush()

        ingest(session, buyer, [(f"congrats +{PHONE} add 0.32$", utcnow() - timedelta(hours=1))])
        session.flush()
        account = session.scalar(select(Account).where(Account.phone == PHONE))

    assert account.availability is Availability.SOLD


def test_one_number_cannot_be_sold_to_one_buyer_twice(data_dir) -> None:
    """The index behind the rule. Without it a credit finalises the older of two sales and the
    newer stays pending for ever, with nothing on any screen able to explain why."""
    with session_scope() as session:
        buyer = _buyer(session)
        offer = _offer(session, buyer, when=utcnow(), price=32)
        for _ in range(2):
            session.add(
                Sale(
                    offer_id=offer.id,
                    buyer_id=buyer.id,
                    account_phone=PHONE,
                    price_cents=32,
                    currency="USD",
                    price_source="button",
                    sold_at=utcnow(),
                    source="buyer_history",
                )
            )
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()
