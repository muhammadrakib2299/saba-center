"""One unreachable channel is a partial result, not a failed run — and it stops being dialled.

From the 2026-09-07 audit, three faults on one path:

* ``ChannelPrivateError`` is mapped in ``read()`` and **not** in ``history()``, so the price
  path raises Telethon's own exception instead of the plain sentence the rest of the app uses;
* the whole sync run is marked FAILED even though the other three buyers updated perfectly —
  the same dishonesty as §188's silent bot, from a different direction;
* and there is nowhere to record the failure, so the channel is dialled again sixty seconds
  later, for ever. When the entity is not cached that path calls ``get_dialogs(500)`` — the
  very request that earns flood waits — once a minute against a channel that will never answer.

A channel the account has been removed from is not a transient error. It needs to be written
down, backed off, and said out loud once.
"""

from __future__ import annotations

import asyncio

from sqlalchemy import select

from app.server.domain.states import SyncRunStatus
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Buyer, BuyerChannel, SellerAccount, SyncRun
from app.server.infra.telegram import Message, set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.infra.telegram.gateway import TelegramError

BOT_PEER = 555
GOOD_CHANNEL = 777
DEAD_CHANNEL = 888


class DeadChannelGateway(FakeGateway):
    """A gateway whose seller can read one channel and not the other."""

    async def seller_session(self, phone: str, session_path):
        session = await super().seller_session(phone, session_path)
        original = session.history

        async def history(peer, *args, **kwargs):
            if int(peer.peer_id) == DEAD_CHANNEL:
                raise TelegramError("This account no longer has access to that chat.")
            return await original(peer, *args, **kwargs)

        session.history = history
        return session


def _seed() -> None:
    with session_scope() as session:
        buyer = Buyer(
            key="botstar",
            display_name="BOT - STAR",
            bot_handle="@STTAR1_BOT",
            peer_id=BOT_PEER,
            commands={"prices": "/cap"},
            active=True,
        )
        session.add(buyer)
        session.flush()
        for peer, title in ((GOOD_CHANNEL, "working"), (DEAD_CHANNEL, "removed")):
            session.add(
                BuyerChannel(
                    buyer_id=buyer.id,
                    channel_peer_id=peer,
                    title=title,
                    joined=True,
                    active=True,
                )
            )
        session.add(
            SellerAccount(
                phone="447700900123",
                authorized=True,
                active=True,
                session_path="ignored-by-the-fake.session",
                label="operator",
            )
        )


def _run():
    from app.server.services.price_sync import sync_all

    fake = DeadChannelGateway()
    fake.add_chat(BOT_PEER, handle="@STTAR1_BOT", replies={"/cap": []})
    fake.chat(GOOD_CHANNEL).history = [
        Message(id=1, peer_id=GOOD_CHANNEL, text="-Syria: 🇸🇾 - $0.75 - +963", at="")
    ]
    set_gateway(fake)
    try:
        return asyncio.run(sync_all(actor="test"))
    finally:
        set_gateway(None)


def _last_status():
    with session_scope() as session:
        row = session.scalars(
            select(SyncRun).where(SyncRun.kind == "price_sync").order_by(SyncRun.id.desc())
        ).first()
        return row.status, row.error


def _dead_row() -> BuyerChannel:
    with session_scope() as session:
        return session.scalars(
            select(BuyerChannel).where(BuyerChannel.channel_peer_id == DEAD_CHANNEL)
        ).one()


def test_one_dead_channel_does_not_fail_a_run_the_others_completed(data_dir) -> None:
    _seed()
    report = _run()

    status, error = _last_status()
    assert status is SyncRunStatus.COMPLETED, f"went red though the other channel read: {error}"
    assert report.parsed >= 1, "the working channel was still read"
    assert any("removed" in s for s in report.skipped), "and the dead one is still reported"


def test_a_dead_channel_is_written_down_and_backed_off(data_dir) -> None:
    """Nowhere to record it meant dialling it again in sixty seconds, for ever."""
    _seed()
    _run()

    row = _dead_row()
    assert row.last_error, "the reason is kept, in the app's own words"
    assert row.retry_after_at is not None and row.retry_after_at > utcnow(), (
        "and it is not dialled again immediately"
    )


def test_a_channel_in_back_off_is_not_dialled(data_dir) -> None:
    """The point of the back-off: the second pass must not repeat the request."""
    _seed()
    _run()
    first = _dead_row().retry_after_at

    report = _run()
    assert any("waiting" in s or "back" in s for s in report.skipped)
    assert _dead_row().retry_after_at == first, "the wait is not restarted by not trying"


def test_a_channel_that_recovers_is_cleared(data_dir) -> None:
    """A notice about a thing that has started working again retires itself."""
    from app.server.services.price_sync import sync_all

    _seed()
    _run()
    assert _dead_row().last_error

    with session_scope() as session:
        row = session.scalars(
            select(BuyerChannel).where(BuyerChannel.channel_peer_id == DEAD_CHANNEL)
        ).one()
        row.retry_after_at = None  # the wait is over

    fake = FakeGateway()  # everything answers now
    fake.add_chat(BOT_PEER, handle="@STTAR1_BOT", replies={"/cap": []})
    for peer in (GOOD_CHANNEL, DEAD_CHANNEL):
        fake.chat(peer).history = [
            Message(id=1, peer_id=peer, text="-Syria: 🇸🇾 - $0.75 - +963", at="")
        ]
    set_gateway(fake)
    try:
        asyncio.run(sync_all(actor="test"))
    finally:
        set_gateway(None)

    row = _dead_row()
    assert not row.last_error
    assert row.retry_after_at is None
