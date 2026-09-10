"""A sentence the parser learns *after* a message was stored still reaches the books.

The operator found this one on the running app, 2026-09-10: `+584146320674` sold to TG-Lion for
$0.90 on 08 September sat **pending, overdue 27h**, while the buyer's own chat held

    🔴 Deleted +584146320674 No Add        (2026-09-09 03:49:05Z)

Two independent faults kept it there, and either one alone was enough.

**One — the stored kind is a snapshot of the parser.** `buyer_history._annotate` stamps
`event_kind` once, when the message is stored, and nothing has ever revisited it;
`reconcile_from_record` then selects on `event_kind`, so a message stamped `NULL` is invisible
to the books for ever, however many patterns are added afterwards. `_TGLION_DELETED` shipped
after that message was stored, so the row still reads `NULL`. This has been corrected by hand
three times — migrations `a2c5e81b4d90`, `e9c4d7f21a58` and `d6a2f04b8e15`, the last of whose
docstring says plainly *"nothing has ever re-derived it"* — and each correction was good until
the next pattern landed. The fourth occurrence cost a real sale, which is the argument for
re-deriving on every pass instead of once per migration.

**Two — `deleted` was not a kind the books acted on.** `_RECORD_KINDS` listed five kinds and
`_apply` branched on four; `EventKind.DELETED` was added to the parser (with a docstring
counting 46 of them on the operator's record) and to `outcomes`, and never to either of these.
So even a *freshly parsed* deletion moved nothing: the sale stayed pending, the offer kept
`unknown`, and the money was counted as still expected.

The rule for re-deriving is the one migration `d6a2f04b8e15` settled and this file holds it to:
**only ever fill a blank.** A pattern later narrowed must never erase a kind a message already
has, because that would hide a real sale from reconciliation. A wrong stored kind is a
different problem and needs a person, not a sweep.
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

#: The operator's own number, and the one the Sales page called overdue.
PHONE = "584146320674"


@pytest.fixture()
def a_pending_sale(data_dir: Path):
    """The sale as the operator's database holds it: handed over, and waiting on TG-Lion."""
    with session_scope() as session:
        buyers_service.seed_buyers(session)
        seller = SellerAccount(phone="8801611345818", authorized=True, active=True, label="S")
        session.add(seller)
        session.flush()
        buyer = buyers_service.get_buyer(session, "tglion")
        offer = Offer(
            account_phone=PHONE,
            buyer_id=buyer.id,
            seller_account_id=seller.id,
            dry_run=False,
            handover_ack_at=utcnow() - timedelta(hours=28),
        )
        session.add(offer)
        session.flush()
        session.add(
            Sale(
                offer_id=offer.id,
                buyer_id=buyer.id,
                account_phone=PHONE,
                price_cents=90,
                sold_at=utcnow() - timedelta(hours=28),
                source="app",
            )
        )
        return seller.id


def _record(session, seller_id: int, text: str, *, message_id: int, kind: str | None):
    """Store one incoming message exactly as `store_buyer_messages` would have.

    `kind=None` is the case this file is about: the row as it was written by a parser that
    could not yet read the sentence.
    """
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
            event_phone=PHONE if kind else None,
            price_cents=0 if kind else None,
        )
    )
    return buyer


def _sale(session) -> Sale:
    return session.scalar(select(Sale).where(Sale.account_phone == PHONE))


def test_a_deletion_the_buyer_reports_voids_its_sale(a_pending_sale) -> None:
    """Fault two, with the kind already stored: `deleted` must move the books.

    TG-Lion signs into everything it was handed and reports one verdict per number, so a
    deletion arrives *after* the hand-over — the buyer had the account, and nothing is coming.
    """
    seller_id = a_pending_sale
    with session_scope() as session:
        buyer = _record(
            session, seller_id, f"🔴 Deleted +{PHONE} No Add", message_id=201, kind="deleted"
        )
        session.flush()
        assert reconciliation.reconcile_from_record(session, buyer) is not None

    with session_scope() as session:
        sale = _sale(session)
        assert sale.rejected_at is not None, "the buyer said No Add; the sale is void"
        assert sale.verified_at is None, "nothing was paid"


def test_a_sentence_stored_before_the_parser_knew_it_is_read_on_the_next_pass(
    a_pending_sale,
) -> None:
    """Fault one, reproduced: the row as the operator's database actually holds it.

    `event_kind` is `NULL` because the pattern shipped after the message was stored. Nothing
    about the text has changed and the parser reads it perfectly well today — the only thing
    standing between the buyer's answer and the books is that nobody ever looked again.
    """
    seller_id = a_pending_sale
    with session_scope() as session:
        buyer = _record(
            session, seller_id, f"🔴 Deleted +{PHONE} No Add", message_id=202, kind=None
        )
        session.flush()
        assert reconciliation.reconcile_from_record(session, buyer) is not None

    with session_scope() as session:
        assert _sale(session).rejected_at is not None, "the buyer's answer reached the books"
        row = session.scalar(select(BuyerMessage).where(BuyerMessage.message_id == 202))
        assert row.event_kind == "deleted", "and the row stopped lying about what it says"
        assert row.event_phone == PHONE


def test_a_credit_stored_blank_is_still_money(a_pending_sale) -> None:
    """The same fault in the direction that costs the operator rather than flatters them.

    A `Congrats` line stored before its pattern existed is a sale that was paid for and never
    booked — which is exactly what BOT - STAR's 1,673 unread messages were (§102).
    """
    seller_id = a_pending_sale
    with session_scope() as session:
        buyer = _record(
            session, seller_id, f"🎉 Congrats +{PHONE} Add 0.90$", message_id=203, kind=None
        )
        session.flush()
        assert reconciliation.reconcile_from_record(session, buyer) is not None

    with session_scope() as session:
        sale = _sale(session)
        assert sale.verified_at is not None, "the buyer paid, and the books say so at last"
        assert sale.rejected_at is None


def test_a_kind_already_stored_is_never_overwritten(a_pending_sale) -> None:
    """The rule migration `d6a2f04b8e15` settled: only ever fill a blank.

    A pattern that is later narrowed must not be able to erase a kind a message already has —
    that would hide a real sale from reconciliation, which is the failure this whole area
    exists to prevent. Stored here is a kind the text does *not* support; the sweep must leave
    it exactly as it found it.
    """
    seller_id = a_pending_sale
    with session_scope() as session:
        buyer = _record(
            session, seller_id, "something nobody can parse", message_id=204, kind="sold"
        )
        session.flush()
        reconciliation.reconcile_from_record(session, buyer)

    with session_scope() as session:
        row = session.scalar(select(BuyerMessage).where(BuyerMessage.message_id == 204))
        assert row.event_kind == "sold", "a stored kind is a person's problem, not a sweep's"


def test_a_sentence_the_parser_still_cannot_read_stays_blank(a_pending_sale) -> None:
    """A price list is not an event, and re-reading it must not invent one.

    Most blanks on the record are `/cap` replies and channel lists — hundreds of them — so the
    sweep passing over them every time has to be free of side effects as well as cheap.
    """
    seller_id = a_pending_sale
    with session_scope() as session:
        buyer = _record(
            session,
            seller_id,
            "We buy from you → (Video)\n[🇺🇿]+998–UZ: 0.30$\n[🇧🇩]+880–BD: 0.10$",
            message_id=205,
            kind=None,
        )
        session.flush()
        reconciliation.reconcile_from_record(session, buyer)

    with session_scope() as session:
        row = session.scalar(select(BuyerMessage).where(BuyerMessage.message_id == 205))
        assert row.event_kind is None, "still not an event about a number"
        assert _sale(session).rejected_at is None, "and it moved nothing"
