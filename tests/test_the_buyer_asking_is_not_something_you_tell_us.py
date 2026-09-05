"""The hand sale notices the buyer asking for the code, instead of waiting to be told.

The drawer's *"The buyer asked — get the code"* button is a person relaying an event the
application can already see. The buyer bot's request arrives in the connected seller account's
own chat, `parse_event` has classified it as `CODE_REQUESTED` since reconciliation existed, and
it is stored with the phone it names and a unique message id — **310 of them on the operator's
machine**, one naming `584241216408` while that number was being hand-sold.

Nothing here detects anything new. What changes is *when*: `sync_buyer_history` reads those
chats every six hours. This reads one chat, for one open sale, every few seconds.

The tests that matter are not "does it notice" — they are the three ways noticing goes wrong:
the wrong sale advances, the same event advances a sale twice, or a stage moves with no message
behind it (**D44**).
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.server.domain.states import Availability, Liveness, OfferStage
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, AuditEvent, Buyer, BuyerMessage, SellerAccount
from app.server.services import buyers as buyers_service
from app.server.services import hand_sale_watch, manual_sales

SOLD = "584241216408"
OTHER = "34600333214"

TGGET_PEER = 7727979280
LION_PEER = 7407502440


def _account(session, phone: str) -> Account:
    account = Account(
        phone=phone,
        country_iso="ve",
        availability=Availability.SELLABLE,
        liveness=Liveness.ALIVE,
        vault_path=f"/vault/{phone}",
        api_id=6,
    )
    session.add(account)
    session.flush()
    return account


def _seller(session) -> SellerAccount:
    seller = SellerAccount(
        phone="8801351643115", authorized=True, active=True, session_path="/vault/seller"
    )
    session.add(seller)
    session.flush()
    return seller


def _message(
    session,
    *,
    seller,
    buyer,
    peer_id: int,
    mid: int,
    phone: str,
    ago_s: int = 1,
    kind="code_requested",
):
    """A buyer message as `store_buyer_messages` would have stored it, already classified."""
    row = BuyerMessage(
        buyer_id=buyer.id,
        seller_account_id=seller.id,
        peer_id=peer_id,
        message_id=mid,
        sent_at=utcnow() - timedelta(seconds=ago_s),
        outgoing=False,
        text="Send me the code for the number",
        event_kind=kind,
        event_phone=phone,
    )
    session.add(row)
    session.flush()
    return row


@pytest.fixture()
def world(data_dir):
    """Two accounts, two buyers, one connected seller — the shape that makes mismatching
    visible. A single sale cannot prove the matching is right; it can only fail to disprove it."""
    with session_scope() as session:
        buyers_service.seed_buyers(session)
        _seller(session)
        for key, peer in (("tg_get2", TGGET_PEER), ("tglion", LION_PEER)):
            buyer = session.scalar(select(Buyer).where(Buyer.key == key))
            buyer.peer_id = peer
        _account(session, SOLD)
        _account(session, OTHER)
        session.flush()
    yield


def _buyer(session, key: str) -> Buyer:
    return session.scalar(select(Buyer).where(Buyer.key == key))


# --------------------------------------------------------------- it notices


def test_the_stage_moves_on_the_buyer_s_own_message(world) -> None:
    """The whole point, and the smallest version of it."""
    with session_scope() as session:
        manual_sales.start(session, SOLD, "tg_get2")
    with session_scope() as session:
        seller = session.scalar(select(SellerAccount))
        message = _message(
            session,
            seller=seller,
            buyer=_buyer(session, "tg_get2"),
            peer_id=TGGET_PEER,
            mid=101,
            phone=SOLD,
        )
        moved = hand_sale_watch.apply_detection(session, phone=SOLD, message=message)

    assert moved is True
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == SOLD))
        offer = manual_sales.open_reservation(session, account)
        assert offer.stage is OfferStage.OTP_REQUESTED


def test_what_moved_it_is_written_down(world) -> None:
    """**D44**: a stage nobody observed is a progress bar lying about a sale. The audit line
    carries the buyer's message id, so the claim can be checked rather than believed."""
    with session_scope() as session:
        manual_sales.start(session, SOLD, "tg_get2")
    with session_scope() as session:
        seller = session.scalar(select(SellerAccount))
        message = _message(
            session,
            seller=seller,
            buyer=_buyer(session, "tg_get2"),
            peer_id=TGGET_PEER,
            mid=4242,
            phone=SOLD,
        )
        hand_sale_watch.apply_detection(session, phone=SOLD, message=message)

    with session_scope() as session:
        entry = session.scalar(
            select(AuditEvent).where(AuditEvent.action == "manual_sale.otp_request_detected")
        )
        assert entry is not None
        assert entry.after["buyer_message_id"] == 4242
        assert entry.actor == "watcher"


# ------------------------------------------------------- it notices the *right* sale


def test_another_buyer_asking_does_not_move_this_sale(world) -> None:
    """Same number, different buyer. Matching on the phone alone is how an operator selling
    one number to two buyers watches the wrong reservation advance."""
    with session_scope() as session:
        manual_sales.start(session, SOLD, "tg_get2")
    with session_scope() as session:
        seller = session.scalar(select(SellerAccount))
        found = hand_sale_watch.find_code_request(
            session,
            seller_id=seller.id,
            buyer_id=_buyer(session, "tg_get2").id,
            phone=SOLD,
            since=utcnow() - timedelta(minutes=5),
        )
        assert found is None, "nothing yet"
        # TG-Lion asks, for the same number. Not this sale.
        _message(
            session,
            seller=seller,
            buyer=_buyer(session, "tglion"),
            peer_id=LION_PEER,
            mid=7,
            phone=SOLD,
        )
        still = hand_sale_watch.find_code_request(
            session,
            seller_id=seller.id,
            buyer_id=_buyer(session, "tg_get2").id,
            phone=SOLD,
            since=utcnow() - timedelta(minutes=5),
        )

    assert still is None, "the sale is with TG GET; TG-Lion asking is a different conversation"


def test_the_same_buyer_asking_for_another_number_does_not_move_this_sale(world) -> None:
    """The multi-sale case, which is the one the operator actually runs into."""
    with session_scope() as session:
        manual_sales.start(session, SOLD, "tg_get2")
    with session_scope() as session:
        seller = session.scalar(select(SellerAccount))
        _message(
            session,
            seller=seller,
            buyer=_buyer(session, "tg_get2"),
            peer_id=TGGET_PEER,
            mid=9,
            phone=OTHER,
        )
        found = hand_sale_watch.find_code_request(
            session,
            seller_id=seller.id,
            buyer_id=_buyer(session, "tg_get2").id,
            phone=SOLD,
            since=utcnow() - timedelta(minutes=5),
        )

    assert found is None, "the buyer asked about a different number"


def test_a_request_from_before_the_sale_started_is_not_this_sale(world) -> None:
    """The same number sold to the same buyer last week asked for a code then too. A sale that
    inherits its predecessor's event is finished before it began."""
    with session_scope() as session:
        seller = session.scalar(select(SellerAccount))
        _message(
            session,
            seller=seller,
            buyer=_buyer(session, "tg_get2"),
            peer_id=TGGET_PEER,
            mid=1,
            phone=SOLD,
            ago_s=86_400,
        )
    with session_scope() as session:
        manual_sales.start(session, SOLD, "tg_get2")
    with session_scope() as session:
        seller = session.scalar(select(SellerAccount))
        account = session.scalar(select(Account).where(Account.phone == SOLD))
        offer = manual_sales.open_reservation(session, account)
        found = hand_sale_watch.find_code_request(
            session,
            seller_id=seller.id,
            buyer_id=_buyer(session, "tg_get2").id,
            phone=SOLD,
            since=offer.queued_at,
        )

    assert found is None, "yesterday's request is not this sale's"


def test_our_own_message_is_never_the_buyer_asking(world) -> None:
    """We send the number *to* the bot; the bot asks *us*. A classifier that reads both
    directions would take our own submission as the answer to itself."""
    with session_scope() as session:
        manual_sales.start(session, SOLD, "tg_get2")
    with session_scope() as session:
        seller = session.scalar(select(SellerAccount))
        row = _message(
            session,
            seller=seller,
            buyer=_buyer(session, "tg_get2"),
            peer_id=TGGET_PEER,
            mid=55,
            phone=SOLD,
        )
        row.outgoing = True
        session.flush()
        found = hand_sale_watch.find_code_request(
            session,
            seller_id=seller.id,
            buyer_id=_buyer(session, "tg_get2").id,
            phone=SOLD,
            since=utcnow() - timedelta(minutes=5),
        )

    assert found is None


# ------------------------------------------------------------------ it notices once


def test_the_same_event_twice_advances_nothing_twice(world) -> None:
    """Buyer events can be re-read — every pass re-reads the same chat. The second application
    of the same message must be a no-op, not a second stage change and a second audit line."""
    with session_scope() as session:
        manual_sales.start(session, SOLD, "tg_get2")
    with session_scope() as session:
        seller = session.scalar(select(SellerAccount))
        message = _message(
            session,
            seller=seller,
            buyer=_buyer(session, "tg_get2"),
            peer_id=TGGET_PEER,
            mid=77,
            phone=SOLD,
        )
        first = hand_sale_watch.apply_detection(session, phone=SOLD, message=message)
    with session_scope() as session:
        message = session.scalar(select(BuyerMessage).where(BuyerMessage.message_id == 77))
        second = hand_sale_watch.apply_detection(session, phone=SOLD, message=message)

    assert first is True and second is False
    with session_scope() as session:
        lines = session.scalars(
            select(AuditEvent).where(AuditEvent.action == "manual_sale.otp_request_detected")
        ).all()
        assert len(lines) == 1, "one event, one audit line"


# --------------------------------------------------------------- and it knows when to stop


@pytest.mark.asyncio
async def test_a_closed_sale_stops_the_watch(world) -> None:
    """The reservation is the watch's reason to exist. Cancelling ends it — otherwise a
    cancelled sale leaves a task re-queueing itself every eight seconds for half an hour."""
    with session_scope() as session:
        manual_sales.start(session, SOLD, "tg_get2")
        manual_sales.cancel(session, SOLD)

    result = await hand_sale_watch.watch_once(SOLD)

    assert result.stop is True
    assert "no longer open" in result.detail


@pytest.mark.asyncio
async def test_a_sale_already_at_the_code_request_stops_the_watch(world) -> None:
    with session_scope() as session:
        manual_sales.start(session, SOLD, "tg_get2")
        account = session.scalar(select(Account).where(Account.phone == SOLD))
        manual_sales.note_code_requested(session, account)

    result = await hand_sale_watch.watch_once(SOLD)

    assert result.stop is True
    assert result.stage == OfferStage.OTP_REQUESTED.value


@pytest.mark.asyncio
async def test_a_sale_that_has_gone_quiet_for_long_enough_stops_the_watch(world) -> None:
    """Long enough **after the number went out** — not after the drawer opened.

    The deadline is counted from `stage_at`, the hand-over. Counted from the reservation, an
    operator who opened a sale, read the checks and sent the number half an hour later got no
    watching at all.
    """
    with session_scope() as session:
        manual_sales.start(session, SOLD, "tg_get2")
        manual_sales.note_handed_over(session, SOLD)
        account = session.scalar(select(Account).where(Account.phone == SOLD))
        offer = manual_sales.open_reservation(session, account)
        offer.stage_at = utcnow() - hand_sale_watch.WATCH_FOR - timedelta(minutes=1)

    result = await hand_sale_watch.watch_once(SOLD)

    assert result.stop is True
    assert "long enough" in result.detail


@pytest.mark.asyncio
async def test_an_old_reservation_still_watched_if_the_number_just_went_out(world) -> None:
    """The other half of the same rule, and the case that was broken: a sale opened an hour ago
    whose number was copied a minute ago is a live sale."""
    with session_scope() as session:
        manual_sales.start(session, SOLD, "tg_get2")
        account = session.scalar(select(Account).where(Account.phone == SOLD))
        offer = manual_sales.open_reservation(session, account)
        offer.queued_at = utcnow() - timedelta(hours=1)
    with session_scope() as session:
        manual_sales.note_handed_over(session, SOLD)

    result = await hand_sale_watch.watch_once(SOLD)

    assert result.stop is False, result.detail


# ------------------------------------------------------------------------- the plumbing


def test_opening_a_sale_does_not_start_a_watch(world) -> None:
    """Nothing has been sent yet.

    The watch used to begin here, which meant polling a buyer's chat every eight seconds about
    a number they had not been given — flood-limit budget spent on a conversation that had not
    started.
    """
    from app.server.infra.models import Task

    with session_scope() as session:
        manual_sales.start(session, SOLD, "tg_get2")

    with session_scope() as session:
        assert not list(session.scalars(select(Task).where(Task.kind == "watch_hand_sale")))


def test_handing_the_number_over_starts_the_watch(world) -> None:
    """Copying the number is the hand-over, and doing it twice — two tabs, a reload, a second
    click — joins the one watch rather than adding a second."""
    from app.server.infra.models import Task

    with session_scope() as session:
        manual_sales.start(session, SOLD, "tg_get2")
        manual_sales.note_handed_over(session, SOLD)
        manual_sales.note_handed_over(session, SOLD)

    with session_scope() as session:
        watches = session.scalars(select(Task).where(Task.kind == "watch_hand_sale")).all()
        assert len(watches) == 1
        assert watches[0].payload["phone"] == SOLD
        assert watches[0].account_id is None, (
            "tagging the watch with the account would block read_login_code behind it (B23)"
        )
        account = session.scalar(select(Account).where(Account.phone == SOLD))
        assert manual_sales.open_reservation(session, account).stage_at is not None


def test_the_state_endpoint_reads_without_reserving(world) -> None:
    """`start` returns the same shape and is idempotent, so the drawer could have polled it —
    but polling a POST that reserves an account is how a refresh takes a number out of
    `sellable`."""
    with session_scope() as session:
        assert manual_sales.state(session, SOLD) is None
        account = session.scalar(select(Account).where(Account.phone == SOLD))
        assert account.availability is Availability.SELLABLE, "reading did not reserve it"

        manual_sales.start(session, SOLD, "tg_get2")
        found = manual_sales.state(session, SOLD)
        assert found is not None
        assert found["phone"] == SOLD
        assert found["buyer"] == "tg_get2"
        assert found["stage"] == OfferStage.SUBMITTING_NUMBER.value


def test_the_watch_may_share_a_worker_with_other_sales() -> None:
    """One open sale's chat is read-only and independent of every other. Queued behind a
    two-minute verification, a live workflow lags by its slowest neighbour."""
    from app.server import worker

    assert "watch_hand_sale" in worker.PARALLEL_KINDS


# ------------------------------------------------------------------- end to end


@pytest.mark.asyncio
async def test_one_pass_reads_the_chat_and_moves_the_sale(world) -> None:
    """The whole loop, through the gateway: an unread message sitting in the buyer's chat is
    read, stored, classified and acted on — with nobody pressing anything.

    The earlier tests hand `apply_detection` a row that is already in the database. This is
    the one that proves the row gets there.
    """
    from app.server.infra.telegram import Message, VerifyOutcome, set_gateway
    from app.server.infra.telegram.fake import FakeGateway

    fake = FakeGateway()
    set_gateway(fake)
    fake.set_account("8801351643115", outcome=VerifyOutcome.ALIVE)
    chat = fake.add_chat(TGGET_PEER, handle="@tg_get2_bot")
    try:
        with session_scope() as session:
            manual_sales.start(session, SOLD, "tg_get2")

        # The bot asks, in its own words, naming the number.
        chat.history.append(
            Message(
                id=8801,
                peer_id=TGGET_PEER,
                # TG GET's own words, copied from the operator's stored chat — not invented.
                # The classifier is marker-driven, so a plausible paraphrase does not match,
                # which is the correct behaviour and was worth finding out here.
                text=f"🇩🇪 The code sent to number +{SOLD}\n\n/cancel",
                at=(utcnow() + timedelta(seconds=1)).isoformat(),
                outgoing=False,
            )
        )

        result = await hand_sale_watch.watch_once(SOLD)

        assert result.detected is True, result.detail
        assert result.message_id == 8801
        assert result.stop is True, "detected — there is nothing left to watch for"

        with session_scope() as session:
            account = session.scalar(select(Account).where(Account.phone == SOLD))
            offer = manual_sales.open_reservation(session, account)
            assert offer.stage is OfferStage.OTP_REQUESTED
            stored = session.scalar(select(BuyerMessage).where(BuyerMessage.message_id == 8801))
            assert stored is not None, "the message was kept, not just read"
            assert stored.event_kind == "code_requested", "and classified on the way in"
            assert stored.event_phone == SOLD
    finally:
        set_gateway(None)


@pytest.mark.asyncio
async def test_a_pass_with_nothing_to_find_keeps_watching(world) -> None:
    """A quiet chat is not a finished sale. The pass reports and asks to be run again."""
    from app.server.infra.telegram import VerifyOutcome, set_gateway
    from app.server.infra.telegram.fake import FakeGateway

    fake = FakeGateway()
    set_gateway(fake)
    fake.set_account("8801351643115", outcome=VerifyOutcome.ALIVE)
    fake.add_chat(TGGET_PEER, handle="@tg_get2_bot")
    try:
        with session_scope() as session:
            manual_sales.start(session, SOLD, "tg_get2")

        result = await hand_sale_watch.watch_once(SOLD)

        assert result.detected is False
        assert result.stop is False, "keep looking"
    finally:
        set_gateway(None)
