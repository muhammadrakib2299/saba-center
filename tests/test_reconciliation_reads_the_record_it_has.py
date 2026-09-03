"""Reconciliation reads every message it has not read, and cannot lose its place.

The bug this file exists for turned the whole feature off without a word. `reconcile_from_record`
kept a per-buyer cursor in `settings` — the last `buyer_messages.id` applied — and on 2026-09-03
the operator's installation held:

    reconcile.watermark:tglion = 9065      max(buyer_messages.id) = 2927

`WHERE id > 9065` matches nothing, for ever. The previous Telegram account had been deleted, its
messages cascaded away, SQLite reused the id space, and the cursor — which lives in `settings`
and so outlived the rows it pointed into — was left six thousand rows past the end of the table.
The job ran every six hours and reported *nothing new*, while eleven paid credits, three
refusals and 130 unbooked sales sat on record unread and the Sales page called them pending.

A cursor is a fact about our reading. `reconciled_at` is a fact about the message.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import BuyerMessage, Offer, Sale, SellerAccount
from app.server.services import buyers as buyers_service
from app.server.services import reconciliation

PHONE = "34600777001"


@pytest.fixture()
def a_pending_sale(data_dir: Path):
    """One sale this app made, waiting on TG-Lion's eighteen-hour credit."""
    with session_scope() as session:
        buyers_service.seed_buyers(session)
        seller = SellerAccount(phone="10000000000", authorized=True, active=True, label="S")
        session.add(seller)
        session.flush()
        buyer = buyers_service.get_buyer(session, "tglion")
        offer = Offer(
            account_phone=PHONE, buyer_id=buyer.id, seller_account_id=seller.id, dry_run=False
        )
        session.add(offer)
        session.flush()
        session.add(
            Sale(
                offer_id=offer.id,
                buyer_id=buyer.id,
                account_phone=PHONE,
                price_cents=80,
                sold_at=utcnow() - timedelta(hours=20),
                source="app",
            )
        )
        return seller.id


def _record(session, seller_id: int, text: str, *, message_id: int, kind: str, phone: str):
    buyer = buyers_service.get_buyer(session, "tglion")
    session.add(
        BuyerMessage(
            buyer_id=buyer.id,
            seller_account_id=seller_id,
            peer_id=buyer.peer_id,
            message_id=message_id,
            sent_at=utcnow(),
            outgoing=False,
            text=text,
            event_kind=kind,
            event_phone=phone,
            price_cents=80,
        )
    )
    return buyer


def _sale(session) -> Sale:
    return session.scalar(select(Sale).where(Sale.account_phone == PHONE))


def test_a_credit_on_record_verifies_the_pending_sale(a_pending_sale) -> None:
    seller_id = a_pending_sale
    with session_scope() as session:
        buyer = _record(
            session,
            seller_id,
            f"🎉 Congrats +{PHONE} Add 0.80$",
            message_id=101,
            kind="sold",
            phone=PHONE,
        )
        session.flush()
        assert reconciliation.reconcile_from_record(session, buyer) is not None

    with session_scope() as session:
        assert _sale(session).verified_at is not None, "the buyer paid and the books say so"


def test_a_refusal_on_record_marks_the_sale_refused(a_pending_sale) -> None:
    """`Freeze … No Add` is money that did not arrive. Two of these were counted as pending."""
    seller_id = a_pending_sale
    with session_scope() as session:
        buyer = _record(
            session,
            seller_id,
            f"❄️ Freeze +{PHONE} No Add",
            message_id=102,
            kind="rejected",
            phone=PHONE,
        )
        session.flush()
        reconciliation.reconcile_from_record(session, buyer)

    with session_scope() as session:
        sale = _sale(session)
        assert sale.rejected_at is not None
        assert sale.verified_at is None


def test_a_message_is_applied_once(a_pending_sale) -> None:
    seller_id = a_pending_sale
    with session_scope() as session:
        buyer = _record(
            session,
            seller_id,
            f"🎉 Congrats +{PHONE} Add 0.80$",
            message_id=103,
            kind="sold",
            phone=PHONE,
        )
        session.flush()
        reconciliation.reconcile_from_record(session, buyer)
        assert reconciliation.unreconciled(session, buyer) == 0
        assert reconciliation.reconcile_from_record(session, buyer) is None, "nothing new"


def test_the_reader_cannot_lose_its_place_when_ids_are_reused(a_pending_sale) -> None:
    """The actual failure, reproduced.

    Delete the account whose messages were on record — they cascade — then let the new
    account's history arrive numbered from the bottom of the reused id space. The old design
    kept a cursor at the *previous* population's high-water mark and matched nothing ever
    again. Nothing here is allowed to depend on an id.
    """
    seller_id = a_pending_sale
    with session_scope() as session:
        buyer = _record(
            session, seller_id, "old traffic", message_id=900, kind="received", phone="34600999999"
        )
        session.flush()
        reconciliation.reconcile_from_record(session, buyer)

    # The account goes, and its messages with it — exactly what `delete_account` does.
    with session_scope() as session:
        session.query(BuyerMessage).delete()
        session.flush()

    # A fresh account's history arrives, numbered far below where the old cursor stood.
    with session_scope() as session:
        buyer = _record(
            session,
            seller_id,
            f"🎉 Congrats +{PHONE} Add 0.80$",
            message_id=1,
            kind="sold",
            phone=PHONE,
        )
        session.flush()
        assert reconciliation.unreconciled(session, buyer) == 1, "a re-synced message is unapplied"
        assert reconciliation.reconcile_from_record(session, buyer) is not None

    with session_scope() as session:
        assert _sale(session).verified_at is not None, "the credit was read despite the low id"


def test_nothing_on_record_is_nothing_to_do(a_pending_sale) -> None:
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, "tglion")
        assert reconciliation.reconcile_from_record(session, buyer) is None
        assert reconciliation.unreconciled(session, buyer) == 0


def test_a_kind_that_moves_nothing_is_not_queued_for_ever(a_pending_sale) -> None:
    """`balance` is a mirror of the buyer's account page, not an event about a number.

    It must not count as outstanding work, or the backlog never empties and every pass pays
    to re-read it.
    """
    seller_id = a_pending_sale
    with session_scope() as session:
        buyer = _record(
            session, seller_id, "your balance is 1$", message_id=104, kind="balance", phone=None
        )
        session.flush()
        assert reconciliation.unreconciled(session, buyer) == 0
