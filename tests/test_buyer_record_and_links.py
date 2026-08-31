"""A connected account links itself to the buyers it already knows, and keeps their record.

Two things the operator asked for on 2026-08-29, both on connect:

* a price channel the account already follows is attached to its buyer **by pinned id** —
  never by title (**D38**); a bot the app knows is noted as reached; nothing else is guessed;
* the last ninety days of the buyer bots' conversations and the price channels' posts are put
  on record (**D39**), with the real dates, and a re-read stores nothing twice.

Everything runs against the in-memory Telegram. Nothing here signs anything out.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.server.infra.db import session_scope
from app.server.infra.models import (
    AuditEvent,
    Buyer,
    BuyerChannel,
    BuyerChannelPost,
    BuyerMessage,
    BuyerPriceHistory,
    SellerAccount,
    SyncRun,
)
from app.server.infra.telegram import Message, set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.infra.telegram.gateway import DialogMeta
from app.server.services.buyers import KNOWN_PRICE_CHANNELS
from app.server.worker import run_once

CSRF = {"X-Requested-With": "tg-sell"}
PHONE = "447700900123"

#: NewOne's channel, as the seeds know it — the id a real scan reports for it.
NEWONE_CHANNEL = next(peer for peer, key in KNOWN_PRICE_CHANNELS.items() if key == "newone")
TGLION_CHANNEL = next(peer for peer, key in KNOWN_PRICE_CHANNELS.items() if key == "tglion")


@pytest.fixture()
def fake_gateway(data_dir):
    fake = FakeGateway()
    set_gateway(fake)
    yield fake
    set_gateway(None)


def _connect(phone: str = PHONE) -> None:
    with session_scope() as session:
        session.add(SellerAccount(phone=phone, authorized=True, active=True, label="op"))


def _unlock(client) -> None:
    assert (
        client.post(
            "/api/v1/auth/unlock", json={"passphrase": "test-passphrase-123"}, headers=CSRF
        ).status_code
        == 200
    )


def _drain_scan(client, phone: str = PHONE) -> dict:
    for _ in range(60):
        run_once()
        scan = client.get(f"/api/v1/sellers/{phone}/conversation-scan").json()
        if scan["status"] in ("completed", "failed", "cancelled"):
            return scan
    return client.get(f"/api/v1/sellers/{phone}/conversation-scan").json()


def _drain(limit: int = 40) -> None:
    for _ in range(limit):
        if not run_once(owner="record-test"):
            break


def _seeded(key: str) -> tuple[int, int]:
    with session_scope() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == key))
        assert buyer is not None and buyer.peer_id, "the seeded buyer is pinned by peer id"
        return buyer.id, int(buyer.peer_id)


def _stamp(when: datetime) -> str:
    return when.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _chat_list(newone_peer: int, tglion_peer: int) -> list[DialogMeta]:
    """What a real account's chat list looks like: the buyers' bots, their channels — one with
    look-alike Cyrillic in the title — a stranger's channel and a person."""
    return [
        DialogMeta(
            peer_id=newone_peer,
            is_user=True,
            is_bot=True,
            title="NewOne Receiver | نیووان رسیور",
            username="Virtual_Nuumberr_bot",
        ),
        DialogMeta(
            peer_id=tglion_peer,
            is_user=True,
            is_bot=True,
            title="• TG-Liои | API •",
            username="TGLionAPI_bot",
        ),
        DialogMeta(
            peer_id=NEWONE_CHANNEL,
            is_channel=True,
            title="NewOne Receiver News | اطلاع رسانی نیووان رسیور",
        ),
        DialogMeta(peer_id=TGLION_CHANNEL, is_channel=True, title="TG-Liои We buy frом you"),
        DialogMeta(peer_id=90001, is_channel=True, title="TG-Lion fan club"),
        DialogMeta(peer_id=90002, is_user=True, title="A friend"),
    ]


# ------------------------------------------------------------------ linking


def test_a_followed_price_channel_is_attached_by_its_pinned_id_on_scan(
    client, fake_gateway
) -> None:
    """The scan sees the channel the seeds know by id, so it becomes that buyer's feed — no
    click, no title matching (the title carries Cyrillic look-alikes on purpose)."""
    _, newone_peer = _seeded("newone")
    _, tglion_peer = _seeded("tglion")
    _connect()
    fake_gateway.set_seller(PHONE, conversations=_chat_list(newone_peer, tglion_peer))
    _unlock(client)

    with session_scope() as session:
        assert session.scalar(select(BuyerChannel)) is None, "nothing attached before the scan"

    client.post(
        f"/api/v1/sellers/{PHONE}/conversation-scan", json={"store_details": True}, headers=CSRF
    )
    assert _drain_scan(client)["status"] == "completed"

    with session_scope() as session:
        channels = {
            (row.channel_peer_id, session.get(Buyer, row.buyer_id).key)
            for row in session.scalars(select(BuyerChannel))
        }
        assert channels == {(NEWONE_CHANNEL, "newone"), (TGLION_CHANNEL, "tglion")}
        attached = session.scalars(
            select(AuditEvent).where(AuditEvent.action == "buyer.channel_auto_attached")
        ).all()
        assert len(attached) == 2
        # The stranger's channel that merely *mentions* a buyer is not touched (D37).
        assert not any(
            row.channel_peer_id == 90001 for row in session.scalars(select(BuyerChannel))
        )

    # The account's card says which buyers it reaches and that each has a feed.
    row = next(s for s in client.get("/api/v1/sellers").json() if s["phone"] == PHONE)
    reached = {b["key"]: b["price_feeds"] for b in row["buyers_reached"]}
    assert reached == {"newone": 1, "tglion": 1}
    # And the buyer now lists the feed, so the picker shows it as attached.
    newone = next(b for b in client.get("/api/v1/buyers").json() if b["key"] == "newone")
    assert [c["peer_id"] for c in newone["channels"]] == [NEWONE_CHANNEL]


def test_a_second_scan_attaches_nothing_twice(client, fake_gateway) -> None:
    _, newone_peer = _seeded("newone")
    _, tglion_peer = _seeded("tglion")
    _connect()
    fake_gateway.set_seller(PHONE, conversations=_chat_list(newone_peer, tglion_peer))
    _unlock(client)

    for _ in range(2):
        client.post(
            f"/api/v1/sellers/{PHONE}/conversation-scan/rescan",
            json={"store_details": True},
            headers=CSRF,
        )
        assert _drain_scan(client)["status"] == "completed"

    with session_scope() as session:
        assert (
            session.scalar(
                select(BuyerChannel).where(BuyerChannel.channel_peer_id == NEWONE_CHANNEL)
            )
            is not None
        )
        assert len(session.scalars(select(BuyerChannel)).all()) == 2


def test_an_unpinned_buyer_is_pinned_from_an_exact_handle_but_a_pinned_one_is_left(
    client, fake_gateway
) -> None:
    """A buyer added by hand with only a handle gains its peer id from the account's own chat
    list; a buyer that already has a pin keeps it, whatever handle the chat carries (B13)."""
    _, tglion_peer = _seeded("tglion")
    with session_scope() as session:
        session.add(
            Buyer(key="newbuyer", display_name="New Buyer", bot_handle="@NewBuyerBot", peer_id=None)
        )
    _connect()
    fake_gateway.set_seller(
        PHONE,
        conversations=[
            DialogMeta(
                peer_id=777001, is_user=True, is_bot=True, title="New Buyer", username="newbuyerbot"
            ),
            DialogMeta(
                peer_id=777002,
                is_user=True,
                is_bot=True,
                title="Impostor",
                username="TGLionAPI_bot",
            ),
        ],
    )
    _unlock(client)
    client.post(
        f"/api/v1/sellers/{PHONE}/conversation-scan", json={"store_details": True}, headers=CSRF
    )
    assert _drain_scan(client)["status"] == "completed"

    with session_scope() as session:
        assert session.scalar(select(Buyer).where(Buyer.key == "newbuyer")).peer_id == 777001
        assert session.scalar(select(Buyer).where(Buyer.key == "tglion")).peer_id == tglion_peer


# ------------------------------------------------------------------ the record


def _script_history(fake_gateway, newone_peer: int, tglion_peer: int) -> datetime:
    """Ninety-one days of buyer chatter and channel posts, with one message too old to keep."""
    now = datetime.now(UTC)
    tglion = fake_gateway.chat(tglion_peer)
    tglion.history.extend(
        [
            Message(
                id=1,
                peer_id=tglion_peer,
                text="/sell",
                at=_stamp(now - timedelta(days=100)),
                outgoing=True,
            ),
            Message(
                id=2,
                peer_id=tglion_peer,
                text="Send phone number ⌕ Prices",
                at=_stamp(now - timedelta(days=100)),
            ),
            Message(
                id=3,
                peer_id=tglion_peer,
                text="/sell",
                at=_stamp(now - timedelta(days=20)),
                outgoing=True,
            ),
            Message(
                id=4,
                peer_id=tglion_peer,
                text="🎉 Congrats +34600333214 Add 1$",
                at=_stamp(now - timedelta(days=19)),
            ),
            Message(
                id=5,
                peer_id=tglion_peer,
                text="❄️ Freeze +34643850914 No Add",
                at=_stamp(now - timedelta(days=2)),
            ),
        ]
    )
    newone_bot = fake_gateway.chat(newone_peer)
    newone_bot.history.append(
        Message(
            id=1,
            peer_id=newone_peer,
            text="Welcome. Open App 2.0",
            at=_stamp(now - timedelta(days=30)),
        )
    )
    channel = fake_gateway.chat(NEWONE_CHANNEL)
    channel.history.extend(
        [
            Message(
                id=10,
                peer_id=NEWONE_CHANNEL,
                text="+964 | Iraq | 2.10$ | 🇮🇶",
                at=_stamp(now - timedelta(days=60)),
            ),
            Message(
                id=11,
                peer_id=NEWONE_CHANNEL,
                text="Withdrawal requests accepted.",
                at=_stamp(now - timedelta(days=40)),
            ),
            Message(
                id=12,
                peer_id=NEWONE_CHANNEL,
                text="+52 | Mexico | 0.47$ | 🇲🇽\n---\n+964 | Iraq | 3.10 | 🇮🇶\n---",
                at=_stamp(now - timedelta(days=3)),
            ),
        ]
    )
    return now


def test_the_first_sync_puts_ninety_days_of_buyer_history_on_record(client, fake_gateway) -> None:
    _, newone_peer = _seeded("newone")
    _, tglion_peer = _seeded("tglion")
    _connect()
    fake_gateway.set_seller(PHONE, conversations=_chat_list(newone_peer, tglion_peer))
    now = _script_history(fake_gateway, newone_peer, tglion_peer)
    _unlock(client)

    started = client.post(f"/api/v1/sellers/{PHONE}/first-sync", headers=CSRF)
    assert started.status_code == 202
    assert [t["kind"] for t in started.json()["tasks"]] == [
        "seller_sync",
        "seller_conversation_scan",
        "seller_history_sync",
        "sync_prices_all",
        "sync_buyer_books",
    ]
    _drain()

    with session_scope() as session:
        messages = session.scalars(select(BuyerMessage).order_by(BuyerMessage.sent_at)).all()
        texts = [m.text for m in messages]
        assert "Send phone number ⌕ Prices" not in texts, "100 days old is outside the window"
        assert "🎉 Congrats +34600333214 Add 1$" in texts
        sold = next(m for m in messages if m.text.startswith("🎉"))
        assert (sold.event_kind, sold.event_phone, sold.price_cents) == ("sold", "34600333214", 100)
        frozen = next(m for m in messages if m.text.startswith("❄️"))
        assert frozen.event_kind == "rejected"
        assert all(m.outgoing for m in messages if m.text == "/sell")
        assert abs(sold.sent_at - (now - timedelta(days=19))).total_seconds() < 5, (
            "the real date, not the read date"
        )

        posts = session.scalars(select(BuyerChannelPost).order_by(BuyerChannelPost.posted_at)).all()
        assert [p.message_id for p in posts] == [10, 11, 12]
        assert [p.quote_count for p in posts] == [1, 0, 2]
        assert posts[-1].quotes[1] == {
            "country_iso": "iq",
            "dial_code": "+964",
            "price_cents": 310,
            "capacity": "unknown",
            "qty_wanted": None,
        }
        # The prices went into the history under their *posted* dates.
        iraq = session.scalars(
            select(BuyerPriceHistory)
            .where(
                BuyerPriceHistory.country_iso == "iq", BuyerPriceHistory.source == "channel_post"
            )
            .order_by(BuyerPriceHistory.seen_at)
        ).all()
        assert [row.price_cents for row in iraq] == [210, 310]
        assert abs(iraq[0].seen_at - (now - timedelta(days=60))).total_seconds() < 5

        seller = session.scalar(select(SellerAccount).where(SellerAccount.phone == PHONE))
        assert seller.history_synced_at is not None
        run = session.scalar(select(SyncRun).where(SyncRun.kind == "buyer_history"))
        assert run is not None and run.target_id == PHONE and run.status.value == "completed"

    # A re-read stores nothing twice. The first top-up legitimately picks up the `/list` the
    # hourly price pull just sent the bot; the one after it finds nothing new at all.
    assert client.post(f"/api/v1/sellers/{PHONE}/history-sync", headers=CSRF).status_code == 202
    _drain()
    first = client.get(f"/api/v1/sellers/{PHONE}/history").json()
    assert client.post(f"/api/v1/sellers/{PHONE}/history-sync", headers=CSRF).status_code == 202
    _drain()
    second = client.get(f"/api/v1/sellers/{PHONE}/history").json()
    assert (second["messages"], second["posts"]) == (first["messages"], first["posts"])
    with session_scope() as session:
        keys = [
            (m.seller_account_id, m.peer_id, m.message_id)
            for m in session.scalars(select(BuyerMessage))
        ]
        assert len(keys) == len(set(keys)), "one row per message, however often it is read"
    assert fake_gateway.logged_out == []


def test_the_record_is_readable_per_buyer_and_by_meaning(client, fake_gateway) -> None:
    _, newone_peer = _seeded("newone")
    _, tglion_peer = _seeded("tglion")
    _connect()
    fake_gateway.set_seller(PHONE, conversations=_chat_list(newone_peer, tglion_peer))
    _script_history(fake_gateway, newone_peer, tglion_peer)
    _unlock(client)
    client.post(f"/api/v1/sellers/{PHONE}/first-sync", headers=CSRF)
    _drain()

    summary = client.get(f"/api/v1/sellers/{PHONE}/history").json()
    assert summary["days"] == 90
    by_key = {b["key"]: b for b in summary["buyers"]}
    assert by_key["tglion"]["messages"] == 3
    assert by_key["tglion"]["sold"] == 1 and by_key["tglion"]["rejected"] == 1
    assert by_key["newone"]["messages"] == 1
    assert [c["buyer_key"] for c in summary["channels"]] == ["newone"] or {
        c["buyer_key"] for c in summary["channels"]
    } >= {"newone"}
    newone_channel = next(c for c in summary["channels"] if c["buyer_key"] == "newone")
    assert (newone_channel["posts"], newone_channel["prices"]) == (3, 3)

    sold = client.get(f"/api/v1/sellers/{PHONE}/history/messages", params={"kind": "sold"}).json()
    assert sold["total"] == 1 and sold["items"][0]["event_phone"] == "34600333214"
    mine = client.get(
        f"/api/v1/sellers/{PHONE}/history/messages", params={"buyer": "newone"}
    ).json()
    assert [m["buyer_key"] for m in mine["items"]] == ["newone"]
    posts = client.get(f"/api/v1/sellers/{PHONE}/history/posts", params={"q": "Mexico"}).json()
    assert posts["total"] == 1 and posts["items"][0]["quote_count"] == 2

    # The card carries the two counts.
    row = next(s for s in client.get("/api/v1/sellers").json() if s["phone"] == PHONE)
    assert row["history_messages"] == 4 and row["history_posts"] == 3
    assert row["history_synced_at"] is not None


def test_history_is_read_only_along_observed_routes(client, fake_gateway) -> None:
    """An account whose scan never saw a buyer's bot does not open a chat with it to read
    history — the same rule the books follow (D36)."""
    _, tglion_peer = _seeded("tglion")
    _connect()
    fake_gateway.set_seller(
        PHONE, conversations=[DialogMeta(peer_id=90002, is_user=True, title="A friend")]
    )
    fake_gateway.chat(tglion_peer).history.append(
        Message(id=1, peer_id=tglion_peer, text="🎉 Congrats +34600333214 Add 1$", at="")
    )
    _unlock(client)
    client.post(f"/api/v1/sellers/{PHONE}/first-sync", headers=CSRF)
    _drain()

    with session_scope() as session:
        assert session.scalar(select(BuyerMessage)) is None
    assert client.get(f"/api/v1/sellers/{PHONE}/history").json()["messages"] == 0


def test_the_minute_channel_pass_keeps_every_post_it_reads(data_dir) -> None:
    """The existing price read now leaves the posts behind as the channel's record, so the
    record keeps growing between the six-hourly top-ups."""
    from pathlib import Path

    from app.server.services.price_sync import sync_all

    with session_scope() as session:
        buyer = Buyer(
            key="tglion",
            display_name="TG-Lion",
            bot_handle="@tglion",
            peer_id=555,
            commands={"prices": "/list"},
            active=True,
        )
        session.add(buyer)
        session.flush()
        session.add(
            BuyerChannel(buyer_id=buyer.id, channel_peer_id=777, title="Lion prices", active=True)
        )
        session.add(
            SellerAccount(
                phone=PHONE,
                authorized=True,
                active=True,
                label="op",
                session_path=str(Path("ignored-by-the-fake.session")),
            )
        )

    fake = FakeGateway()
    fake.add_chat(555, handle="@tglion", replies={"/list": ["🇺🇿+998–UZ: 0.40$"]})
    channel = fake.add_chat(777, handle="@lionprices")
    channel.history.extend(
        [
            Message(id=1, peer_id=777, text="+49 | 🇩🇪 | Germany | 1.30$", at=""),
            Message(id=2, peer_id=777, text="Happy new year everyone 🎉", at=""),
        ]
    )
    set_gateway(fake)
    try:
        asyncio.run(sync_all(actor="test", channels_only=True))
        asyncio.run(sync_all(actor="test", channels_only=True))
    finally:
        set_gateway(None)

    with session_scope() as session:
        posts = session.scalars(
            select(BuyerChannelPost).order_by(BuyerChannelPost.message_id)
        ).all()
        assert [(p.message_id, p.quote_count) for p in posts] == [(1, 1), (2, 0)], "once, not twice"
        assert posts[0].seller_account_id is not None
