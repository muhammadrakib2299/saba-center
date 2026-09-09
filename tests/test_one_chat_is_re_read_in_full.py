"""A chat can be re-read in full, so old messages gain what the record has since learned.

The top-up asks Telegram only for what came *after* the last message already stored — its own
``min_id`` cursor, less ``EDIT_LOOKBACK``. That is the right shape for a five-minute poll and
the wrong shape for a parser that has just learned something new: BOT - STAR's receipts go back
to 2026-08-10, and the buttons that carry their prices will never arrive for any of them,
because none of those messages will ever be *after* the cursor again.

This is the backlog's standing trap — *"a stored ``event_kind`` is a snapshot of a parser that
keeps changing"* — and it is how 1,673 messages sat at ``event_kind = NULL`` and produced zero
sales in §102. A full re-read is the answer, once per buyer, deliberately.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.server.domain.states import ConversationScanStatus, ConversationType
from app.server.infra.db import session_scope
from app.server.infra.models import (
    AccountConversation,
    Buyer,
    BuyerMessage,
    ConversationScan,
    SellerAccount,
)
from app.server.infra.telegram import Message, set_gateway
from app.server.infra.telegram.fake import FakeGateway

PHONE = "447700900123"
RECEIPT = "🇹🇭 Account +66820937389 received!"
OFFER_BUTTON = "You will get 0.32$"


def _stamp(when: datetime) -> str:
    return when.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _chat(peer: int, old: datetime, *, buttons: tuple[str, ...] = ()) -> list[Message]:
    """The receipt, then sixty later messages on top of it.

    The depth is the point. A top-up asks for everything after ``last_id - EDIT_LOOKBACK``,
    so the newest fifty bubbles *are* re-read every five minutes and a recent receipt fills
    its own buttons in with no help. Push it past that window — which is where all 144 of
    BOT - STAR's are, four weeks back — and only a full re-read can reach it.
    """
    receipt = Message(
        id=500, peer_id=peer, text=RECEIPT, at=_stamp(old), outgoing=False, buttons=buttons
    )
    later = [
        Message(
            id=501 + n,
            peer_id=peer,
            text=f"- Welcome to the account reception bot . ({n})",
            at=_stamp(old + timedelta(minutes=n + 1)),
            outgoing=False,
        )
        for n in range(60)
    ]
    return [receipt, *later]


def _seed() -> int:
    """BOT - STAR, with an observed route from one connected account.

    Created here rather than taken from the seed: the buyer seeds run at application start-up
    and this test needs only the schema.
    """
    with session_scope() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "botstar"))
        if buyer is None:
            buyer = Buyer(
                key="botstar",
                display_name="BOT - STAR",
                bot_handle="@STTAR1_BOT",
                peer_id=7791593059,
                commands={"prices": "/cap"},
                active=True,
            )
            session.add(buyer)
            session.flush()
        peer = int(buyer.peer_id)
        seller = SellerAccount(phone=PHONE, authorized=True, active=True, label="op")
        session.add(seller)
        session.flush()
        scan = ConversationScan(
            seller_account_id=seller.id, status=ConversationScanStatus.COMPLETED
        )
        session.add(scan)
        session.flush()
        session.add(
            AccountConversation(
                seller_account_id=seller.id,
                scan_id=scan.id,
                external_conversation_id=peer,
                conversation_type=ConversationType.BOT,
                title="BOT - STAR",
            )
        )
    return peer


def _sync(**kwargs):
    from app.server.services.buyer_history import sync_seller_history

    return asyncio.run(sync_seller_history(PHONE, **kwargs))


def _stored_price() -> int | None:
    with session_scope() as session:
        row = session.scalars(
            select(BuyerMessage).where(BuyerMessage.text.like("%received%"))
        ).first()
        return None if row is None else row.price_cents


def test_a_full_rescan_fills_in_the_buttons_of_messages_already_stored(data_dir) -> None:
    """The 144 sales already on record, in miniature."""
    peer = _seed()
    fake = FakeGateway()
    set_gateway(fake)
    try:
        old = datetime.now(UTC) - timedelta(days=20)
        # Stored the way the record held it before there was anywhere to put a button.
        fake.chat(peer).history = _chat(peer, old)
        _sync()
        assert _stored_price() is None, "nothing to read yet — the button was not carried"

        # The same message, as Telegram has always been willing to hand it over.
        fake.chat(peer).history = _chat(peer, old, buttons=(OFFER_BUTTON,))

        # A top-up asks only for what came after id 500, so it never sees it again.
        _sync()
        assert _stored_price() is None, "the incremental cursor cannot reach its own past"

        # The full re-read ignores that cursor for this one buyer.
        _sync(rescan="botstar")
        assert _stored_price() == 32
    finally:
        set_gateway(None)


def test_a_rescan_of_another_buyer_leaves_this_chat_on_its_cursor(data_dir) -> None:
    """Scoped to the buyer named, so one expensive read does not become four."""
    peer = _seed()
    fake = FakeGateway()
    set_gateway(fake)
    try:
        old = datetime.now(UTC) - timedelta(days=20)
        fake.chat(peer).history = _chat(peer, old)
        _sync()
        fake.chat(peer).history = _chat(peer, old, buttons=(OFFER_BUTTON,))
        _sync(rescan="tglion")
        assert _stored_price() is None
    finally:
        set_gateway(None)
