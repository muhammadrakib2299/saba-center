"""A silent bot is not a failed run when its prices are arriving anyway.

BOT - STAR stopped answering ``/cap`` on **2026-08-10**. It was asked 91 times and replied
exactly once — the first time. Nobody noticed for four weeks, and the reason nobody noticed is
that nothing was actually lost: its price channel works, and kept working, 677 posts and 59
countries current to the hour (SESSION §188).

What the silence cost was **honesty**. Every hourly pass put *"no reply to /cap"* into
``report.errors``, and one error marks the whole run FAILED — so three runs a day went red for
a buyer whose prices were fine, next to three other buyers that had updated perfectly. A run
that cries wolf is one the operator stops reading, and the next real outage goes with it.

So the rule this file pins: **silence is a skip when there is another live source, and a
failure when there is not.** A buyer with no channel and no reply genuinely has no prices, and
that must still go red.
"""

from __future__ import annotations

import asyncio

from sqlalchemy import select

from app.server.domain.states import SyncRunStatus
from app.server.infra.db import session_scope
from app.server.infra.models import Buyer, BuyerChannel, PriceAlert, SellerAccount, SyncRun
from app.server.infra.telegram import Message, set_gateway
from app.server.infra.telegram.fake import FakeGateway

BOT_PEER = 555
CHANNEL_PEER = 777


def _seed(*, with_channel: bool) -> None:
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
        if with_channel:
            session.add(
                BuyerChannel(
                    buyer_id=buyer.id,
                    channel_peer_id=CHANNEL_PEER,
                    title="BOT - STAR prices",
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


def _gateway(*, bot_answers: str | None, channel_post: str | None) -> FakeGateway:
    fake = FakeGateway()
    # A bot that is asked and says nothing at all — not an error, not an echo. That is
    # exactly what the record shows for ninety consecutive asks.
    fake.add_chat(
        BOT_PEER, handle="@STTAR1_BOT", replies={"/cap": [bot_answers] if bot_answers else []}
    )
    if channel_post is not None:
        fake.chat(CHANNEL_PEER).history = [
            Message(id=1, peer_id=CHANNEL_PEER, text=channel_post, at="")
        ]
    return fake


def _run(fake: FakeGateway):
    from app.server.services.price_sync import sync_all

    set_gateway(fake)
    try:
        return asyncio.run(sync_all(actor="test"))
    finally:
        set_gateway(None)


def _last_run_status():
    with session_scope() as session:
        row = session.scalars(
            select(SyncRun).where(SyncRun.kind == "price_sync").order_by(SyncRun.id.desc())
        ).first()
        return row.status, row.error


def _open_alerts(code: str) -> list[PriceAlert]:
    with session_scope() as session:
        return list(
            session.scalars(
                select(PriceAlert).where(
                    PriceAlert.code == code, PriceAlert.acknowledged_at.is_(None)
                )
            )
        )


def test_a_silent_bot_with_a_live_channel_does_not_fail_the_run(data_dir) -> None:
    _seed(with_channel=True)
    report = _run(_gateway(bot_answers=None, channel_post="-Syria: 🇸🇾 - $0.75 - +963"))

    status, error = _last_run_status()
    assert status is SyncRunStatus.COMPLETED, f"went red on a working buyer: {error}"
    assert not report.errors
    assert any("no reply" in s for s in report.skipped), "the silence is still reported, plainly"


def test_the_same_silence_raises_one_alert_not_one_per_pass(data_dir) -> None:
    """Three passes, one alert. The failure mode this replaces wrote a fresh FAILED row every
    hour; an alert per pass would be the same noise wearing a different hat."""
    _seed(with_channel=True)
    for _ in range(3):
        _run(_gateway(bot_answers=None, channel_post="-Syria: 🇸🇾 - $0.75 - +963"))

    assert len(_open_alerts("no_reply")) == 1


def test_a_silent_bot_with_no_channel_still_fails_the_run(data_dir) -> None:
    """The guard. No reply and no channel means no prices, and that is a real failure."""
    _seed(with_channel=False)
    report = _run(_gateway(bot_answers=None, channel_post=None))

    status, _error = _last_run_status()
    assert status is SyncRunStatus.FAILED
    assert any("no reply" in e for e in report.errors)


def test_the_alert_retires_when_the_bot_answers_again(data_dir) -> None:
    """It clears itself, the way ``parse_failed`` does — the operator should never have to
    dismiss a notice about a thing that has since started working."""
    _seed(with_channel=True)
    _run(_gateway(bot_answers=None, channel_post="-Syria: 🇸🇾 - $0.75 - +963"))
    assert len(_open_alerts("no_reply")) == 1

    _run(_gateway(bot_answers="1-🇸🇾 +963-SY: $0.75", channel_post=None))
    assert _open_alerts("no_reply") == []
