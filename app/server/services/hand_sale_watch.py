"""Watching one hand-sale's buyer chat, so the operator stops telling us what we can see.

The manual flow asks the operator to press *"The buyer asked — get the code"*. That click is a
person relaying an event this application is already capable of observing: the buyer bot's
request for the OTP arrives as a message in the connected seller account's own chat with that
bot, and :func:`domain.buyer_messages.parse_event` has classified it as
:attr:`EventKind.CODE_REQUESTED` for as long as reconciliation has existed. There are **310 such
events already stored** on this machine, one of them naming ``584241216408`` while the operator
was hand-selling it.

So nothing here detects anything new. What it changes is *when*: ``sync_buyer_history`` reads
those chats **every six hours**, which is the right cadence for a ledger and useless to somebody
waiting at a drawer. This reads one chat — the one buyer, for the one sale that is open — every
few seconds, for as long as that sale is open, and then stops.

**Nothing is inferred.** **D44** is the rule the manual flow was built on: a stage nobody
observed is a progress bar lying about a sale. The stage only ever advances on a *stored
message* that parses as a code request and *names this sale's own number*, and the id of the
message that proved it goes into the audit line — so the claim can be checked afterwards
rather than believed.

Idempotent twice over. :func:`buyer_history.store_buyer_messages` is already unique on
``(seller, peer, message id)``, so re-reading a chat stores nothing new and classifies nothing
twice; and the stage is only moved when it is not already there, so the same event arriving
twice advances nothing twice.

The operator's button stays. It is the fallback for the case this cannot cover — a sale made
from a Telegram account the app does not hold — and it now writes the same stage this does.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.buyer_messages import EventKind
from ..domain.states import OfferStage
from ..infra.db import session_scope, utcnow
from ..infra.logging import get_logger
from ..infra.models import Buyer, BuyerMessage, SellerAccount
from ..infra.telegram import PinnedPeer
from . import audit, buyer_history, inventory, manual_sales

log = get_logger("hand_sale_watch")

#: How long to keep looking **after the number went out**. Counted from the hand-over rather
#: than from the reservation, because the two can be half an hour apart: an operator opens a
#: sale, reads the checks, and sends the number when they are ready. Measured from the wrong
#: end, a number copied at minute twenty-five got five minutes of watching.
#:
#: Generous on purpose. A buyer bot usually asks within seconds, but it queues, it rate-limits,
#: and the operator's connection is not always quick — the failure this exists to avoid is a
#: watch that gives up while the buyer is still thinking. ``release_abandoned`` gives the
#: account itself back at sixty minutes, which is the real backstop.
WATCH_FOR = timedelta(minutes=45)

#: Seconds between passes. Each is one `get_messages` against one bot chat, which is cheap —
#: but every account in this stock shares an api_id, so flood limits are shared (**V5**) and
#: this is deliberately not a tight loop.
WATCH_EVERY_SECONDS = 8

#: Messages to read per pass. The read is bounded by time as well; this guards a chat that is
#: busy for reasons that have nothing to do with this sale.
READ_LIMIT = 25


@dataclass
class WatchResult:
    """What one pass saw. Returned to the worker, which decides whether to look again."""

    phone: str
    stage: str | None = None
    detected: bool = False
    """Whether *this* pass is the one that moved the sale to ``otp_requested``."""
    message_id: int | None = None
    """The buyer message that proved it — never inferred, always quotable."""
    stop: bool = False
    """No reason to look again: the sale advanced, closed, or ran out of time."""
    detail: str = ""


def _seller(session: Session) -> SellerAccount | None:
    """The connected account whose chats these are.

    The hand sale happens in the operator's own Telegram, and this can only see it because
    that is the same account the app holds. An operator selling from a phone the app does not
    have is invisible here — which is the case the manual button remains for.

    One rule, in `sellers.connected_account`, because the sale's books now name the same
    account: this watch reading one chat and the offer saying whose sale it was must not be
    able to disagree about which Telegram the hand-over went through.
    """
    from .sellers import connected_account

    return connected_account(session)


def find_code_request(
    session: Session, *, seller_id: int, buyer_id: int, phone: str, since: datetime
) -> BuyerMessage | None:
    """The stored message saying *this* buyer asked for *this* number's code.

    Four things have to line up and all four are columns rather than inferences: the buyer the
    sale names, the number the sale names, a moment after the sale started, and a message that
    came *from* the bot. Matching on fewer is how an operator selling three numbers at once
    watches the wrong one advance.
    """
    return session.scalar(
        select(BuyerMessage)
        .where(
            BuyerMessage.seller_account_id == seller_id,
            BuyerMessage.buyer_id == buyer_id,
            BuyerMessage.event_kind == EventKind.CODE_REQUESTED.value,
            BuyerMessage.event_phone == phone,
            BuyerMessage.sent_at >= since,
            BuyerMessage.outgoing.is_(False),
        )
        .order_by(BuyerMessage.sent_at.desc())
        .limit(1)
    )


def apply_detection(session: Session, *, phone: str, message: BuyerMessage) -> bool:
    """Move this sale to ``otp_requested`` because a message said so. Did it move?

    The audit line carries the buyer's message id, so *"the buyer asked at 00:13"* is a claim
    with its evidence attached rather than a stage the app decided to believe.
    """
    account = inventory.get_account(session, phone)
    offer = manual_sales.open_reservation(session, account)
    if offer is None or offer.stage is OfferStage.OTP_REQUESTED:
        return False
    offer.stage = OfferStage.OTP_REQUESTED
    offer.stage_at = message.sent_at or utcnow()
    audit.record(
        session,
        action="manual_sale.otp_request_detected",
        actor="watcher",
        entity_type="account",
        entity_id=phone,
        after={
            "offer_id": offer.id,
            "buyer_message_id": message.message_id,
            "observed_at": (message.sent_at or utcnow()).isoformat(),
        },
    )
    log.info(
        "hand_sale.otp_requested",
        phone=phone,
        offer_id=offer.id,
        buyer_message_id=message.message_id,
    )
    return True


async def watch_once(phone: str) -> WatchResult:
    """One pass: read the buyer's chat, store what is new, and see whether we were asked.

    Reading and deciding are deliberately one call. A pass that stores messages without
    looking at them — or looks at yesterday's without reading today's — lags the workflow by
    exactly one poll, which is the bug this exists to remove.
    """
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        offer = manual_sales.open_reservation(session, account)
        if offer is None:
            return WatchResult(phone, stop=True, detail="the sale is no longer open")
        if offer.stage is OfferStage.OTP_REQUESTED:
            return WatchResult(
                phone,
                stage=str(offer.stage),
                stop=True,
                detail="already at the code request",
            )
        # Matching still reaches back to the reservation — a buyer that asked between the
        # operator copying and the click registering must not be missed — but the *deadline*
        # runs from the hand-over, which is when the buyer was actually given anything.
        started = offer.queued_at or utcnow()
        handed_over = offer.stage_at or started
        if utcnow() - handed_over > WATCH_FOR:
            return WatchResult(
                phone, stage=str(offer.stage), stop=True, detail="watched long enough"
            )

        buyer = session.get(Buyer, offer.buyer_id) if offer.buyer_id else None
        seller = _seller(session)
        if buyer is None or seller is None or not buyer.peer_id:
            return WatchResult(
                phone,
                stop=True,
                detail="no connected account, or this buyer has no pinned peer",
            )
        seller_id, seller_phone = seller.id, seller.phone
        buyer_id, peer_id = buyer.id, int(buyer.peer_id)

        # The chat may already hold the answer — the six-hourly sync, or an earlier pass.
        found = find_code_request(
            session, seller_id=seller_id, buyer_id=buyer_id, phone=phone, since=started
        )
        if found is not None and apply_detection(session, phone=phone, message=found):
            return WatchResult(
                phone,
                stage=OfferStage.OTP_REQUESTED.value,
                detected=True,
                message_id=found.message_id,
                stop=True,
                detail="the buyer asked for the code",
            )

    # Nothing stored says so yet, so go and look. Outside the session: this is the network.
    from .sellers import open_seller

    client = None
    try:
        client = await open_seller(seller_phone)
        messages = await client.history(
            PinnedPeer(peer_id=peer_id, kind="bot"), limit=READ_LIMIT, since=started
        )
    except Exception as exc:
        # A chat we could not read this second is not a sale that failed. The next pass tries
        # again, and the operator's own button is still underneath.
        log.info("hand_sale.read_failed", phone=phone, error=str(exc))
        return WatchResult(phone, detail=f"could not read the buyer's chat: {exc}")
    finally:
        if client is not None:
            with contextlib.suppress(Exception):
                await client.close()

    with session_scope() as session:
        buyer = session.get(Buyer, buyer_id)
        if buyer is None:  # pragma: no cover - defensive
            return WatchResult(phone, stop=True, detail="the buyer row went away")
        stored = buyer_history.store_buyer_messages(
            session,
            buyer=buyer,
            seller_id=seller_id,
            peer_id=peer_id,
            messages=messages,
            floor=started,
        )
        found = find_code_request(
            session, seller_id=seller_id, buyer_id=buyer_id, phone=phone, since=started
        )
        if found is not None and apply_detection(session, phone=phone, message=found):
            return WatchResult(
                phone,
                stage=OfferStage.OTP_REQUESTED.value,
                detected=True,
                message_id=found.message_id,
                stop=True,
                detail="the buyer asked for the code",
            )
        return WatchResult(phone, detail=f"{stored} new message(s), no code request yet")
