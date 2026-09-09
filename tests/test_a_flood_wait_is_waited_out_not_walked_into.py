"""Telegram's own wait is written down, so the next run does not walk straight back into it.

Found live on 2026-09-08, selling thirteen numbers to TG-LioN. The run died in **0.2 seconds**
having reached no account at all:

    A wait of 517 seconds is required
    (caused by InvokeWithLayerRequest(InitConnectionRequest(GetConfigRequest)))

That is a Telegram FloodWait on the *connected account*, hit on the very first connection —
earned honestly, by ~690 connections through it in a few hours (469 `verify_account` and 218
`reproxy_and_verify` tasks). §193's 4.2 made it *visible*: `flood_sleep_threshold=0` means
Telethon raises the wait instead of silently sleeping through it on the worker's serial lane.

But only the **price** path wrote it down. `cooldown_until` was NULL on both connected accounts
while the log carried twenty-five separate flood waits between 385 and 576 seconds, so
`sellers_for` — which has always filtered on that column — had nothing to filter on, and every
run walked back into the same wait and failed the same way. Three sell runs died that way
before anyone read the word "wait" in the log.

It belongs in ``open_seller`` because §193's 4.1 routed all eleven openers through it: one
place to catch it, and every path that touches a connected account is covered.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.server.domain.errors import AppError
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import SellerAccount
from app.server.infra.telegram import set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.infra.telegram.gateway import FloodWait

PHONE = "447700900123"


class FloodingGateway(FakeGateway):
    """Telegram, refusing to talk to this account for another 517 seconds."""

    def __init__(self, seconds: int = 517) -> None:
        super().__init__()
        self.seconds = seconds

    async def seller_session(self, phone: str, session_path):
        raise FloodWait(f"A wait of {self.seconds} seconds is required", retry_after_s=self.seconds)


def _seed() -> None:
    with session_scope() as session:
        session.add(
            SellerAccount(
                phone=PHONE,
                authorized=True,
                active=True,
                session_path="ignored-by-the-fake.session",
                label="operator",
            )
        )


def _seller() -> SellerAccount:
    with session_scope() as session:
        return session.scalars(select(SellerAccount)).one()


def test_a_flood_wait_is_written_onto_the_account(data_dir) -> None:
    from app.server.services.sellers import open_seller

    _seed()
    fake = FloodingGateway(517)
    set_gateway(fake)
    try:
        with pytest.raises(AppError) as refused:
            asyncio.run(open_seller(PHONE))
    finally:
        set_gateway(None)

    row = _seller()
    assert row.cooldown_until is not None, "the wait must outlive the request that met it"
    ahead = (row.cooldown_until - utcnow()).total_seconds()
    assert 400 < ahead <= 520, f"expected ~517s of cooldown, got {ahead:.0f}s"
    assert "517" in str(refused.value) or "wait" in str(refused.value).lower()


def test_the_account_is_then_skipped_until_the_wait_is_over(data_dir) -> None:
    """`sellers_for` has always filtered on `cooldown_until`. Now it has something to read."""
    from app.server.services.price_sync import sellers_for
    from app.server.services.sellers import open_seller

    _seed()
    set_gateway(FloodingGateway(517))
    try:
        with pytest.raises(AppError):
            asyncio.run(open_seller(PHONE))
    finally:
        set_gateway(None)

    from app.server.domain.states import SellerRole

    with session_scope() as session:
        assert sellers_for(session, SellerRole.PRICES) == [], (
            "an account Telegram is refusing must not be handed to the next run"
        )


def test_the_wait_expires_and_the_account_comes_back(data_dir) -> None:
    """A cooldown is a pause, not a demotion: nothing is deauthorised by a flood wait."""
    from app.server.domain.states import SellerRole
    from app.server.services.price_sync import sellers_for

    _seed()
    with session_scope() as session:
        row = session.scalars(select(SellerAccount)).one()
        row.cooldown_until = utcnow() - timedelta(seconds=1)

    with session_scope() as session:
        assert len(sellers_for(session, SellerRole.PRICES)) == 1
    assert _seller().authorized is True


def test_an_ordinary_failure_does_not_set_a_cooldown(data_dir) -> None:
    """Only Telegram's own wait pauses an account. A dropped connection is not a wait, and
    silencing an account for eight minutes over one is its own outage."""
    from app.server.infra.telegram.gateway import TelegramError
    from app.server.services.sellers import open_seller

    class BrokenGateway(FakeGateway):
        async def seller_session(self, phone: str, session_path):
            raise TelegramError("Could not connect as the seller: the exit went away")

    _seed()
    set_gateway(BrokenGateway())
    try:
        with pytest.raises(AppError):
            asyncio.run(open_seller(PHONE))
    finally:
        set_gateway(None)

    assert _seller().cooldown_until is None
