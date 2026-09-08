"""The record is read every five minutes, and the screens follow the connected account (D63).

Everything a buyer says to a connected account lands in the buyer record, and the record is
what verifies a sale, voids a refused one, and fills the profile's Buyer history tab. It was
topped up every six hours, the tab never refetched on its own, the Sales page never heard a sale
settle, and a connected account's chat counts were the day it was connected. Now the top-up is
a Site Setting (five minutes), a top-up asks Telegram only for what came after the record, the
chat list is re-read hourly, and the live stream tells the browser about the record, the sales
that settle, the sellers, the accounts, the books and the syncs — so each screen refetches the
moment the fact lands rather than on its own clock.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select

from app.server import jobs, worker
from app.server.domain.buyer_messages import parse_balance
from app.server.domain.states import (
    ConversationScanStatus,
    ConversationType,
    SyncRunStatus,
    TaskState,
)
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import (
    Account,
    AccountConversation,
    BuyerBalanceRow,
    BuyerMessage,
    ConversationScan,
    Sale,
    SellerAccount,
    Task,
)
from app.server.infra.telegram import Message, set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.infra.telegram.gateway import DialogMeta
from app.server.services import buyer_history, conversations, live, sync_runs
from app.server.services.buyers import get_buyer, seed_buyers
from app.server.services.importing import Importer
from app.server.worker import run_once
from tests.conftest import TEST_PASSPHRASE, make_pair

CSRF = {"X-Requested-With": "tg-sell"}
PHONE = "447700900123"
STOCK = "34600333214"

BOTSTAR_BALANCE = (
    "💵 Your user account in the robot:\n\n👤ID: 1425822773\n💰 Your balance: 0$\n\n"
    "⏰ This post was taken in 2026/09/04 - 11:44:27"
)


def _unlock(client) -> None:
    response = client.post(
        "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF
    )
    assert response.status_code == 200, response.text


def _connect(session, phone: str = PHONE, **kwargs) -> SellerAccount:
    fields = {"authorized": True, "active": True, "label": "op", **kwargs}
    row = SellerAccount(phone=phone, **fields)
    session.add(row)
    session.flush()
    return row


# ------------------------------------------------------------------- the cadence


def test_the_record_cadence_is_a_setting_under_prices(client, data_dir) -> None:
    _unlock(client)
    rows = {row["key"]: row for row in client.get("/api/v1/settings").json()}
    assert rows["buyer_history_seconds"]["section"] == "prices"
    assert rows["buyer_history_seconds"]["value"] == 300, "five minutes, not six hours"
    job = next(j for j in jobs.JOBS if j.kind == "sync_buyer_history")
    assert jobs.every(job) == timedelta(seconds=300)

    response = client.put(
        "/api/v1/settings/buyer_history_seconds", json={"value": 120}, headers=CSRF
    )
    assert response.status_code == 200, response.text
    assert jobs.every(job) == timedelta(seconds=120), "the scheduler follows the setting"
    assert (
        client.put("/api/v1/settings/buyer_history_seconds", json={"value": 10}, headers=CSRF)
    ).status_code == 422, "a read every ten seconds is a flood wait, not a setting"


def test_the_history_summary_says_how_often(client, data_dir) -> None:
    with session_scope() as session:
        seed_buyers(session)
        _connect(session)
    _unlock(client)
    summary = client.get(f"/api/v1/sellers/{PHONE}/history").json()
    assert summary["every_seconds"] == 300


def test_the_rescan_is_hourly_and_the_top_up_is_paced() -> None:
    kinds = {job.kind: job for job in jobs.JOBS}
    assert kinds["seller_conversation_rescan"].every == timedelta(hours=1)
    assert kinds["sync_buyer_history"].interval_setting == "buyer_history_seconds"


# ------------------------------------------------------------------- the top-up


def test_a_top_up_asks_only_for_what_came_after_the_record(client, data_dir) -> None:
    """Telegram's own `min_id` cursor: a little before the newest stored message, so the last
    few bubbles are read again (an edited receipt, D62) and nothing older is paged through."""
    fake = FakeGateway()
    set_gateway(fake)
    try:
        with session_scope() as session:
            seed_buyers(session)
            buyer = get_buyer(session, "tglion")
            peer = int(buyer.peer_id)
            _connect(session)
        fake.set_seller(
            PHONE,
            conversations=[
                DialogMeta(
                    peer_id=peer,
                    is_user=True,
                    is_bot=True,
                    title="• TG-Liои | API •",
                    username="TGLionAPI_bot",
                )
            ],
        )
        fake.chat(peer).history.append(
            Message(id=4, peer_id=peer, text="🎉 Congrats +34600333214 Add 1$", at="")
        )
        _unlock(client)
        assert client.post(f"/api/v1/sellers/{PHONE}/first-sync", headers=CSRF).status_code == 202
        for _ in range(40):
            if not run_once(owner="record-test"):
                break

        first = [call for call in fake.seller_calls if call[0] == "history"]
        assert first and all(call[2] is None for call in first), "the first read has no record"

        # Now the record holds a message with a high id; the next top-up starts just below it.
        with session_scope() as session:
            seller = session.scalar(select(SellerAccount).where(SellerAccount.phone == PHONE))
            session.add(
                BuyerMessage(
                    buyer_id=buyer.id,
                    seller_account_id=seller.id,
                    peer_id=peer,
                    message_id=500,
                    sent_at=utcnow(),
                    outgoing=False,
                    text="Select price list type:",
                )
            )
        fake.seller_calls.clear()
        asyncio.run(buyer_history.sync_seller_history(PHONE))
        reads = [call for call in fake.seller_calls if call[0] == "history"]
        assert ("history", PHONE, 500 - buyer_history.EDIT_LOOKBACK) in reads
    finally:
        set_gateway(None)


def test_bot_stars_balance_reads_as_its_books() -> None:
    books = parse_balance(BOTSTAR_BALANCE)
    assert books is not None
    assert books.account_id == 1425822773
    assert books.balance_cents == 0


# ------------------------------------------------------------------- the stream


def test_the_stream_reports_what_the_screens_wait_on(data_dir, tmp_path: Path) -> None:
    source = tmp_path / "delivery"
    make_pair(source, STOCK)
    Importer().run(source, verify_after=False, check_proxies=False)
    with session_scope() as session:
        seed_buyers(session)
        buyer = get_buyer(session, "tglion")
        buyer_id, peer = buyer.id, int(buyer.peer_id)
        seller = _connect(session)
        seller_id = seller.id
        sale = Sale(
            account_phone=STOCK,
            account_country_iso="es",
            buyer_id=buyer_id,
            price_cents=70,
            price_source="marker",
            source="app",
        )
        session.add(sale)
        session.flush()
        sale_id = sale.id

    with session_scope() as session:
        cursor = live.open_cursor(session)
        assert live.poll(session, cursor) == [], "nothing has moved since the cursor opened"

        # The record moves: one message stored.
        session.add(
            BuyerMessage(
                buyer_id=buyer_id,
                seller_account_id=seller_id,
                peer_id=peer,
                message_id=1,
                sent_at=utcnow(),
                outgoing=False,
                text="🎉 Congrats +34600333214 Add 1$",
                event_kind="sold",
                event_phone=STOCK,
                price_cents=100,
            )
        )
        session.flush()
        events = live.poll(session, cursor)
        assert [e["type"] for e in events] == ["record.updated"]
        assert events[0]["messages"] == 1

        # A sale settles — stamped three hours *back*, the way the record pass stamps it with
        # the buyer's own message time. A clock would miss it; the state does not.
        sale = session.get(Sale, sale_id)
        sale.verified_at = utcnow() - timedelta(hours=3)
        session.flush()
        events = live.poll(session, cursor)
        assert [(e["type"], e["state"]) for e in events] == [("sale.updated", "verified")]

        sale.rejected_at = utcnow()
        session.flush()
        assert [(e["type"], e["state"]) for e in live.poll(session, cursor)] == [
            ("sale.updated", "rejected")
        ]

        # The connected account is checked, then its record topped up.
        seller = session.get(SellerAccount, seller_id)
        seller.last_check_at = utcnow()
        session.flush()
        assert [(e["type"], e["what"]) for e in live.poll(session, cursor)] == [
            ("seller.updated", "checked")
        ]
        seller.history_synced_at = utcnow()
        session.flush()
        assert [(e["type"], e["what"]) for e in live.poll(session, cursor)] == [
            ("seller.updated", "history")
        ]

        # An inventory row moves.
        account = session.scalar(select(Account).where(Account.phone == STOCK))
        account.updated_at = utcnow()
        session.flush()
        events = live.poll(session, cursor)
        assert [e["type"] for e in events] == ["account.updated"]
        assert events[0]["count"] == 1

        # The buyer's books are read again.
        session.add(
            BuyerBalanceRow(
                buyer_id=buyer_id,
                seller_account_id=seller_id,
                balance_cents=690,
                source="command",
                raw="💰 - Total balance: 6.90$",
            )
        )
        session.flush()
        events = live.poll(session, cursor)
        assert [e["type"] for e in events] == ["books.updated"]
        assert events[0]["balance_cents"] == 690

        # A sync finishes.
        run_id = sync_runs.start(
            session, kind="buyer_history", target_type="seller", target_id=PHONE
        ).id
        session.flush()
        sync_runs.finish(session, run_id, status=SyncRunStatus.COMPLETED, updated=3)
        session.flush()
        events = live.poll(session, cursor)
        assert [(e["type"], e["kind"], e["status"]) for e in events] == [
            ("sync.finished", "buyer_history", "completed")
        ]

        assert live.poll(session, cursor) == [], "and then it is quiet again"


# ------------------------------------------------------------------ the screens


def test_the_buyers_card_knows_what_the_buyer_said_lately(client, data_dir) -> None:
    with session_scope() as session:
        seed_buyers(session)
        buyer = get_buyer(session, "tglion")
        seller = _connect(session)
        now = utcnow()

        def said(text: str, kind: str | None, ago: timedelta, message_id: int) -> None:
            session.add(
                BuyerMessage(
                    buyer_id=buyer.id,
                    seller_account_id=seller.id,
                    peer_id=int(buyer.peer_id),
                    message_id=message_id,
                    sent_at=now - ago,
                    outgoing=False,
                    text=text,
                    event_kind=kind,
                    event_phone=STOCK if kind else None,
                )
            )

        said("📥 Account Received completed", "received", timedelta(hours=1), 1)
        said("🎉 Congrats +34600333214 Add 1$", "sold", timedelta(hours=2), 2)
        said("❄️ Freeze +34600333214 No Add", "rejected", timedelta(hours=3), 3)
        said("Select price list type:", None, timedelta(hours=4), 4)
        said("🎉 Congrats +34600333214 Add 1$", "sold", timedelta(days=3), 5)
        session.add(
            Sale(
                account_phone=STOCK,
                account_country_iso="es",
                buyer_id=buyer.id,
                price_cents=40,
                price_source="marker",
                source="app",
                rejected_at=now,
            )
        )

    _unlock(client)
    card = next(b for b in client.get("/api/v1/buyers").json() if b["key"] == "tglion")
    assert (
        card["lately_messages"],
        card["lately_received"],
        card["lately_sold"],
        card["lately_refused"],
    ) == (4, 1, 1, 1)
    assert card["last_message_at"] is not None
    assert (card["refused_count"], card["refused_cents"]) == (1, 40)
    assert card["sales_count"] == 1, "a refused sale is still a sale on the books"

    summary = client.get("/api/v1/sales/summary").json()
    assert (summary["rejected_count"], summary["rejected_cents"]) == (1, 40)


def test_the_hourly_rescan_queues_one_scan_per_connected_account(data_dir) -> None:
    with session_scope() as session:
        _connect(session, "447700900001")
        _connect(session, "447700900002", active=False)
        session.add(SellerAccount(phone="447700900003", authorized=False, active=True, label="x"))

    assert worker._seller_conversation_rescan({}) == {"queued": ["447700900001"]}
    with session_scope() as session:
        tasks = session.scalars(
            select(Task).where(
                Task.kind == "seller_conversation_scan", Task.state == TaskState.PENDING
            )
        ).all()
        assert len(tasks) == 1
    # A scan already pending is not queued twice.
    assert worker._seller_conversation_rescan({}) == {"queued": []}


def test_a_completed_scan_refreshes_the_cards_counts(data_dir) -> None:
    with session_scope() as session:
        seller = _connect(session)
        seller.dialogs = {"total": 90, "unread": 40}
        scan = ConversationScan(
            seller_account_id=seller.id,
            status=ConversationScanStatus.COMPLETED,
            total_conversations=5,
        )
        session.add(scan)
        session.flush()
        rows = [
            ("bot", 1, False, 0),
            ("bot", 2, False, 0),
            ("person", 3, False, 3),
            ("channel", 4, True, 0),
            ("supergroup", 5, False, 0),
        ]
        for kind, peer, archived, unread in rows:
            session.add(
                AccountConversation(
                    seller_account_id=seller.id,
                    scan_id=scan.id,
                    external_conversation_id=peer,
                    conversation_type=ConversationType(kind),
                    title=f"chat {peer}",
                    is_archived=archived,
                    unread_count=unread,
                )
            )
        session.flush()
        dialogs = conversations.refresh_seller_dialogs(session, scan.id)
        assert dialogs == {
            "total": 5,
            "private": 1,
            "bots": 2,
            "groups": 1,
            "channels": 1,
            "archived": 1,
            "unread": 3,
            # How many chats hold anything, beside how much they hold — the sum alone was a
            # figure nobody could act on (§198).
            "unread_chats": 1,
        }
        assert seller.dialogs == dialogs and seller.dialogs_at is not None
