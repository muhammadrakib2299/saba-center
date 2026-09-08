"""A flood wait is written down, not slept through.

From the 2026-09-07 audit. Telethon's default ``flood_sleep_threshold`` is 60, which means a
flood wait of up to a minute is *slept inside the call* — on the worker's serial lane, with a
task lease running and every other job behind it. The wait is real either way; the difference
is whether the app spends it blocked or gets on with something else.

And only ``seller_health`` ever persisted ``cooldown_until``. The price path met the same wait
every sixty seconds, blocked on it, and left nothing behind — so the next pass walked straight
back into it, and ``sellers_for`` (which already filters on ``cooldown_until``) had nothing to
filter on.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from sqlalchemy import select

from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Buyer, BuyerChannel, SellerAccount
from app.server.infra.telegram import VerifyOutcome, set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.infra.telegram.gateway import VerifyResult

PHONE = "447700900123"
BOT_PEER = 555
CHANNEL_PEER = 777


class FloodingGateway(FakeGateway):
    """A connected account Telegram is currently rate-limiting."""

    async def seller_session(self, phone: str, session_path):
        session = await super().seller_session(phone, session_path)

        async def whoami() -> VerifyResult:
            return VerifyResult(
                VerifyOutcome.UNREACHABLE, detail="flood wait 900s", retry_after_s=900
            )

        session.whoami = whoami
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
        session.add(
            BuyerChannel(
                buyer_id=buyer.id,
                channel_peer_id=CHANNEL_PEER,
                title="prices",
                joined=True,
                active=True,
            )
        )
        session.add(
            SellerAccount(
                phone=PHONE,
                authorized=True,
                active=True,
                session_path="ignored-by-the-fake.session",
                label="operator",
            )
        )


def test_a_flood_wait_met_by_the_price_pass_is_persisted(data_dir) -> None:
    """`sellers_for` has always filtered on `cooldown_until`; nothing on this path ever set
    it, so the filter could not fire and the next pass walked back into the same wait."""
    from app.server.services.price_sync import sync_all

    _seed()
    fake = FloodingGateway()
    set_gateway(fake)
    try:
        asyncio.run(sync_all(actor="test"))
    finally:
        set_gateway(None)

    with session_scope() as session:
        row = session.scalars(select(SellerAccount)).one()

    assert row.cooldown_until is not None, "the wait is written down"
    assert row.cooldown_until > utcnow(), "and it is in the future"


def test_the_seller_client_never_sleeps_inside_a_call() -> None:
    """`flood_sleep_threshold=0` makes Telethon *raise* rather than block the serial lane.

    Asserted against the source because the alternative is standing up a real Telethon client:
    the same shape as `test_a_channel_is_read_as_a_channel`, which reads `price_sync.py` to
    check a call it cannot otherwise observe.
    """
    source = Path("app/server/infra/telegram/telethon_gateway.py").read_text(encoding="utf-8")
    assert source.count("flood_sleep_threshold=0") >= 2, (
        "both the account client and the seller client must refuse to sleep in-call"
    )
