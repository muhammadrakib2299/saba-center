"""A chat busier than one read is paged back to the window floor.

The first live import (2026-08-29) filled the 3,000-message read of the second account's
TG-Lion chat in eighteen days, not ninety. The record therefore pages *older* from the oldest
stored message until the floor — and a re-run continues rather than restarting.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.server.infra.db import session_scope
from app.server.infra.models import Buyer, BuyerChannelPost, BuyerMessage, SellerAccount
from app.server.infra.telegram import Message, set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.infra.telegram.gateway import DialogMeta
from app.server.services import buyer_history
from app.server.services.buyers import KNOWN_PRICE_CHANNELS
from app.server.worker import run_once

CSRF = {"X-Requested-With": "tg-sell"}
PHONE = "447700900123"
NEWONE_CHANNEL = next(peer for peer, key in KNOWN_PRICE_CHANNELS.items() if key == "newone")


@pytest.fixture()
def fake_gateway(data_dir):
    fake = FakeGateway()
    set_gateway(fake)
    yield fake
    set_gateway(None)


def _stamp(when: datetime) -> str:
    return when.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _setup(client, fake_gateway) -> tuple[int, datetime]:
    with session_scope() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "tglion"))
        tglion_peer = int(buyer.peer_id)
        session.add(SellerAccount(phone=PHONE, authorized=True, active=True, label="op"))
    fake_gateway.set_seller(
        PHONE,
        conversations=[
            DialogMeta(
                peer_id=tglion_peer,
                is_user=True,
                is_bot=True,
                title="TG-Lion",
                username="TGLionAPI_bot",
            ),
            DialogMeta(peer_id=NEWONE_CHANNEL, is_channel=True, title="NewOne Receiver News"),
        ],
    )
    assert (
        client.post(
            "/api/v1/auth/unlock", json={"passphrase": "test-passphrase-123"}, headers=CSRF
        ).status_code
        == 200
    )
    return tglion_peer, datetime.now(UTC)


def _drain(limit: int = 60) -> None:
    for _ in range(limit):
        if not run_once(owner="backfill-test"):
            break


def test_a_busy_bot_chat_is_paged_back_to_the_floor_and_no_further(
    client, fake_gateway, monkeypatch
) -> None:
    monkeypatch.setattr(buyer_history, "HISTORY_MESSAGE_LIMIT", 5)
    monkeypatch.setattr(buyer_history, "BACKFILL_PAGE", 4)
    tglion_peer, now = _setup(client, fake_gateway)

    # Ids 101–102 are older than the window; 103–116 are inside it, oldest first. High ids,
    # because the fake numbers the `/list` the price pull sends from 1 — those outgoing
    # messages are real record too, and are simply left out of the assertions below.
    chat = fake_gateway.chat(tglion_peer)
    chat.history.extend(
        [
            Message(
                id=101, peer_id=tglion_peer, text="ancient 1", at=_stamp(now - timedelta(days=100))
            ),
            Message(
                id=102, peer_id=tglion_peer, text="ancient 2", at=_stamp(now - timedelta(days=95))
            ),
        ]
        + [
            Message(
                id=i,
                peer_id=tglion_peer,
                text=f"message {i}",
                at=_stamp(now - timedelta(days=85 - (i - 103) * 6)),
            )
            for i in range(103, 117)
        ]
    )

    def _incoming_ids() -> list[int]:
        with session_scope() as session:
            return sorted(
                m.message_id
                for m in session.scalars(select(BuyerMessage))
                if not m.outgoing and m.peer_id == tglion_peer
            )

    client.post(f"/api/v1/sellers/{PHONE}/first-sync", headers=CSRF)
    _drain()
    assert _incoming_ids() == list(range(103, 117)), (
        "everything inside the window, nothing outside it"
    )

    # A top-up finds the floor already reached and pages nothing more.
    before = fake_gateway.calls.count(("read", PHONE, tglion_peer))
    assert client.post(f"/api/v1/sellers/{PHONE}/history-sync", headers=CSRF).status_code == 202
    _drain()
    assert _incoming_ids() == list(range(103, 117))
    assert fake_gateway.calls.count(("read", PHONE, tglion_peer)) - before <= 1, (
        "at most one look past the oldest stored message, which finds the floor"
    )


def test_a_busy_channel_is_paged_back_too(client, fake_gateway, monkeypatch) -> None:
    monkeypatch.setattr(buyer_history, "HISTORY_POST_LIMIT", 2)
    monkeypatch.setattr(buyer_history, "BACKFILL_PAGE", 2)
    _tglion_peer, now = _setup(client, fake_gateway)

    channel = fake_gateway.chat(NEWONE_CHANNEL)
    channel.history.extend(
        [
            Message(
                id=10,
                peer_id=NEWONE_CHANNEL,
                text="+964 | Iraq | 1.00$ | 🇮🇶",
                at=_stamp(now - timedelta(days=120)),
            ),
            Message(
                id=11,
                peer_id=NEWONE_CHANNEL,
                text="+964 | Iraq | 2.00$ | 🇮🇶",
                at=_stamp(now - timedelta(days=80)),
            ),
            Message(
                id=12,
                peer_id=NEWONE_CHANNEL,
                text="+52 | Mexico | 0.40$ | 🇲🇽",
                at=_stamp(now - timedelta(days=50)),
            ),
            Message(
                id=13,
                peer_id=NEWONE_CHANNEL,
                text="Open again",
                at=_stamp(now - timedelta(days=20)),
            ),
            Message(
                id=14,
                peer_id=NEWONE_CHANNEL,
                text="+964 | Iraq | 3.10 | 🇮🇶",
                at=_stamp(now - timedelta(days=2)),
            ),
        ]
    )

    client.post(f"/api/v1/sellers/{PHONE}/first-sync", headers=CSRF)
    _drain()

    with session_scope() as session:
        posts = sorted(
            (p.message_id, p.quote_count) for p in session.scalars(select(BuyerChannelPost))
        )
    assert posts == [(11, 1), (12, 1), (13, 0), (14, 1)], "the 120-day-old post stays outside"
