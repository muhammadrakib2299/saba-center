"""The conversations export carries every row, in three shapes; a connected account can be
deleted with its record; and the table holds the latest scan only.

Found on 2026-08-31 on the operator's laptop: the Conversations tab said 388 and the CSV had
200 rows. The account had 97 chats — four scans' rows stacked on one another, read through a
listing that named no scan, exported through a page bound. All three are pinned here.
"""

from __future__ import annotations

import io
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from app.server.domain.states import (
    ConversationScanStatus,
    ConversationType,
    RunState,
    TaskState,
)
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import (
    AccountConversation,
    AuditEvent,
    Buyer,
    BuyerBalanceRow,
    BuyerChannel,
    BuyerChannelPost,
    BuyerMessage,
    ConversationScan,
    SellerAccount,
    SellRun,
    SyncRun,
    Task,
)
from app.server.infra.telegram import set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.infra.telegram.gateway import DialogDetails, DialogMeta
from app.server.infra.telegram.telethon_gateway import _dialog_to_meta
from app.server.services import sellers as sellers_service
from app.server.worker import enqueue, run_once

CSRF = {"X-Requested-With": "tg-sell"}
PHONE = "447700900123"
BASE = f"/api/v1/sellers/{PHONE}"


@pytest.fixture()
def fake_gateway(data_dir):
    fake = FakeGateway()
    set_gateway(fake)
    yield fake
    set_gateway(None)


def _connect(phone: str = PHONE) -> None:
    with session_scope() as session:
        session.add(
            SellerAccount(
                phone=phone,
                authorized=True,
                active=True,
                label="op",
                username="op",
                telegram_user_id=1001,
            )
        )


def _unlock(client) -> None:
    response = client.post(
        "/api/v1/auth/unlock", json={"passphrase": "test-passphrase-123"}, headers=CSRF
    )
    assert response.status_code == 200


def _scan(client, fake_gateway, metas: list[DialogMeta]) -> dict:
    """Make ``metas`` the account's conversations and run a detail-keeping scan to the end."""
    fake_gateway.set_seller(PHONE, conversations=metas)
    accepted = client.post(f"{BASE}/conversation-scan", json={"store_details": True}, headers=CSRF)
    assert accepted.status_code == 202, accepted.text
    scan = accepted.json()
    for _ in range(60):
        run_once()
        scan = client.get(f"{BASE}/conversation-scan").json()
        if scan["status"] in ("completed", "failed", "cancelled"):
            break
    assert scan["status"] == "completed", scan
    return scan


def _many(n: int) -> list[DialogMeta]:
    """``n`` chats: a person, a bot, a supergroup and a channel, round and round."""
    out: list[DialogMeta] = []
    for i in range(1, n + 1):
        shape = i % 4
        out.append(
            DialogMeta(
                peer_id=i,
                is_user=shape in (0, 1),
                is_bot=shape == 1,
                is_supergroup=shape == 2,
                is_channel=shape == 3,
                title=f"Chat {i:03d}",
                username=f"chat{i}" if i % 3 == 0 else "",
            )
        )
    return out


def _count(session, model) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


# ------------------------------------------------------------------ the export


def test_the_export_carries_every_row_in_every_shape(client, fake_gateway) -> None:
    """250 chats is more than a page (50) and more than the old bound (200)."""
    _connect()
    _unlock(client)
    scan = _scan(client, fake_gateway, _many(250))
    assert scan["total_conversations"] == 250

    csv = client.get(f"{BASE}/conversations/export.csv")
    assert csv.status_code == 200, csv.text
    assert csv.content.startswith("﻿".encode())  # Excel needs the mark to read UTF-8
    lines = csv.content.decode("utf-8-sig").splitlines()
    assert lines[0].startswith("Type,Chat kind,Name,First name,Last name,Username,Link,")
    assert len(lines) == 251
    disposition = csv.headers["content-disposition"]
    assert disposition.startswith('attachment; filename="telegram-conversations-447700900123-')
    assert disposition.endswith('.csv"')

    payload = client.get(f"{BASE}/conversations/export.json").json()
    assert payload["total"] == 250
    assert len(payload["conversations"]) == 250
    assert payload["counts"] == {
        "person": 62,
        "bot": 63,
        "group": 0,
        "supergroup": 63,
        "channel": 62,
        "unknown": 0,
    }
    assert payload["account"]["phone"] == PHONE
    assert payload["scan"]["id"] == scan["id"]
    # People first, then bots, groups, channels; by name within each.
    assert [c["type"] for c in payload["conversations"][:62]] == ["person"] * 62
    assert payload["conversations"][0]["name"] == "Chat 004"

    from openpyxl import load_workbook

    book = load_workbook(io.BytesIO(client.get(f"{BASE}/conversations/export.xlsx").content))
    assert book.sheetnames == ["Summary", "All", "People", "Bots", "Groups", "Channels"]
    assert book["All"].max_row == 251
    assert book["People"].max_row == 63
    assert book["Bots"].max_row == 64
    assert book["Groups"].max_row == 64
    assert book["Channels"].max_row == 63
    assert book["All"].freeze_panes == "A2"
    assert book["All"].auto_filter.ref is not None


def test_the_export_flattens_what_the_scan_kept(client, fake_gateway) -> None:
    _connect()
    _unlock(client)
    forever = datetime(2038, 1, 19, 3, 14, 7, tzinfo=UTC)
    ana = DialogMeta(
        peer_id=11,
        is_user=True,
        title="Ana Sá",
        username="ana",
        verified=True,
        is_pinned=True,
        last_activity_at=datetime(2026, 8, 30, 10, 0, tzinfo=UTC),
        unread_count=3,
        details=DialogDetails(
            first_name="Ana",
            last_name="Sá",
            phone="351900000000",
            is_contact=True,
            is_premium=True,
            last_seen="recently",
            has_photo=True,
            mute_until=forever,
            unread_mentions=2,
            last_message_id=77,
            last_message_outgoing=True,
            has_draft=True,
        ),
    )
    news = DialogMeta(
        peer_id=22,
        is_channel=True,
        title='=HYPERLINK("x")',
        participants=1200,
        details=DialogDetails(
            chat_kind="broadcast",
            is_creator=True,
            is_admin=True,
            joined_at=datetime(2024, 5, 1, tzinfo=UTC),
            protected_content=True,
            has_linked_chat=True,
        ),
    )
    _scan(client, fake_gateway, [ana, news])

    # The API row carries the record as stored.
    rows = client.get(f"{BASE}/conversations").json()["items"]
    stored = next(r for r in rows if r["username"] == "ana")["details"]
    assert stored["is_premium"] is True
    assert stored["verified"] is True
    assert stored["phone"] == "351900000000"
    assert stored["mute_until"] == "2038-01-19T03:14:07.000Z"

    payload = client.get(f"{BASE}/conversations/export.json").json()
    by_name = {c["name"]: c for c in payload["conversations"]}
    person = by_name["Ana Sá"]
    assert person["type"] == "person"
    assert (person["first_name"], person["last_name"]) == ("Ana", "Sá")
    assert person["link"] == "https://t.me/ana"
    assert person["telegram_id"] == 11
    assert person["phone"] == "351900000000"
    assert person["premium"] is True
    assert person["contact"] is True
    assert person["verified"] is True
    assert person["muted"] is True
    assert person["mute_until"] == "2038-01-19T03:14:07.000Z"
    assert person["last_message_by"] == "you"
    assert person["last_message_id"] == 77
    assert person["unread"] == 3
    assert person["unread_mentions"] == 2
    assert person["pinned"] is True
    assert person["last_seen"] == "recently"
    assert person["has_photo"] is True
    assert person["has_draft"] is True
    assert person["scam"] is False  # known and no — not unknown
    assert person["last_message_at"] == "2026-08-30T10:00:00.000Z"
    channel = by_name['=HYPERLINK("x")']
    assert channel["chat_kind"] == "broadcast"
    assert channel["creator"] is True
    assert channel["admin"] is True
    assert channel["members"] == 1200
    assert channel["joined_at"] == "2024-05-01T00:00:00.000Z"
    assert channel["protected_content"] is True
    assert channel["linked_chat"] is True
    assert channel["link"] == ""

    text = client.get(f"{BASE}/conversations/export.csv").content.decode("utf-8-sig")
    assert "'=HYPERLINK" in text  # disarmed, like every CSV the app writes
    assert "forever" in text
    assert "351900000000" in text
    assert "recently" in text
    assert "2026-08-30T10:00:00.000Z" in text

    from openpyxl import load_workbook

    book = load_workbook(io.BytesIO(client.get(f"{BASE}/conversations/export.xlsx").content))
    sheet = book["All"]
    header = [cell.value for cell in sheet[1]]
    rows_by_name = {row[header.index("Name")].value: row for row in sheet.iter_rows(min_row=2)}
    assert rows_by_name['=HYPERLINK("x")'][header.index("Name")].data_type == "s"
    ana_row = rows_by_name["Ana Sá"]
    assert ana_row[header.index("Link")].hyperlink.target == "https://t.me/ana"
    assert ana_row[header.index("Muted until (UTC)")].value == "forever"
    assert ana_row[header.index("Last message (UTC)")].value == datetime(2026, 8, 30, 10, 0)
    assert ana_row[header.index("Premium")].value == "yes"
    assert ana_row[header.index("Scam")].value == "no"
    assert ana_row[header.index("Phone")].value == "351900000000"
    assert book["People"].max_row == 2
    assert book["Channels"].max_row == 2
    assert book["Summary"]["A1"].value == "Account"
    assert book["Summary"]["B1"].value == "op"


def test_rows_from_before_the_details_read_export_as_unknown_not_no(client, fake_gateway) -> None:
    _connect()
    _unlock(client)
    with session_scope() as session:
        seller = session.scalar(select(SellerAccount).where(SellerAccount.phone == PHONE))
        scan = ConversationScan(
            seller_account_id=seller.id,
            status=ConversationScanStatus.COMPLETED,
            total_conversations=1,
            finished_at=utcnow(),
        )
        session.add(scan)
        session.flush()
        session.add(
            AccountConversation(
                seller_account_id=seller.id,
                scan_id=scan.id,
                external_conversation_id=5,
                conversation_type=ConversationType.BOT,
                title="old bot",
                username="oldbot",
                details=None,
            )
        )
    record = client.get(f"{BASE}/conversations/export.json").json()["conversations"][0]
    assert record["name"] == "old bot"
    assert record["verified"] is None
    assert record["premium"] is None
    assert record["muted"] is None
    assert record["link"] == "https://t.me/oldbot"
    line = (
        client.get(f"{BASE}/conversations/export.csv").content.decode("utf-8-sig").splitlines()[1]
    )
    assert line.startswith("bot,,old bot,,,oldbot,https://t.me/oldbot,5,")


# ------------------------------------------------------------------ the latest scan only


def test_a_rescan_replaces_the_previous_rows_instead_of_stacking_them(client, fake_gateway) -> None:
    _connect()
    _unlock(client)
    _scan(client, fake_gateway, _many(6))
    _scan(client, fake_gateway, _many(6))

    assert client.get(f"{BASE}/conversations").json()["total"] == 6
    assert client.get(f"{BASE}/conversations/export.json").json()["total"] == 6
    with session_scope() as session:
        assert _count(session, AccountConversation) == 6
        assert _count(session, ConversationScan) == 2  # the scans themselves are history


def test_a_listing_answers_from_the_latest_scan_while_old_rows_linger(client, fake_gateway) -> None:
    """A database from before 2026-08-31 still holds every scan's rows until its next rescan."""
    _connect()
    _unlock(client)
    scan_ids: list[int] = []
    with session_scope() as session:
        seller = session.scalar(select(SellerAccount).where(SellerAccount.phone == PHONE))
        for stack, n in ((1, 3), (2, 2)):
            scan = ConversationScan(
                seller_account_id=seller.id,
                status=ConversationScanStatus.COMPLETED,
                total_conversations=n,
                finished_at=utcnow(),
            )
            session.add(scan)
            session.flush()
            scan_ids.append(scan.id)
            for i in range(n):
                session.add(
                    AccountConversation(
                        seller_account_id=seller.id,
                        scan_id=scan.id,
                        external_conversation_id=stack * 100 + i,
                        conversation_type=ConversationType.BOT,
                        title=f"bot {stack}.{i}",
                    )
                )

    listing = client.get(f"{BASE}/conversations").json()
    assert listing["total"] == 2
    assert {r["title"] for r in listing["items"]} == {"bot 2.0", "bot 2.1"}
    text = client.get(f"{BASE}/conversations/export.csv").content.decode("utf-8-sig")
    assert len(text.splitlines()) == 3
    # Naming the older scan still reads it — history is kept, only the default changed.
    older = client.get(f"{BASE}/conversations", params={"scan_id": scan_ids[0]}).json()
    assert older["total"] == 3


# ------------------------------------------------------------------ deleting an account


def test_delete_removes_the_account_and_everything_recorded_through_it(
    client, fake_gateway, data_dir
) -> None:
    _connect()
    _unlock(client)
    _scan(client, fake_gateway, _many(6))
    session_file = sellers_service.seller_session_path(PHONE)
    session_file.write_bytes(b"not a real session")
    photo = sellers_service.seller_photo_path(PHONE)
    photo.write_bytes(b"jpg")

    with session_scope() as session:
        seller = session.scalar(select(SellerAccount).where(SellerAccount.phone == PHONE))
        buyer = Buyer(
            key="testbuyer", display_name="Test buyer", bot_handle="@test_bot", peer_id=555
        )
        session.add(buyer)
        session.flush()
        channel = BuyerChannel(
            buyer_id=buyer.id,
            channel_peer_id=777,
            title="prices",
            invite_or_handle="",
            joined=True,
            active=True,
        )
        session.add(channel)
        session.flush()
        session.add(
            BuyerMessage(
                buyer_id=buyer.id,
                seller_account_id=seller.id,
                peer_id=555,
                message_id=1,
                sent_at=utcnow(),
                outgoing=False,
                text="Congrats",
            )
        )
        session.add(
            BuyerBalanceRow(buyer_id=buyer.id, seller_account_id=seller.id, balance_cents=100)
        )
        session.add(
            BuyerChannelPost(
                channel_id=channel.id,
                buyer_id=buyer.id,
                seller_account_id=seller.id,
                message_id=9,
                posted_at=utcnow(),
                text="62 | ID | Indonesia | 0.20$",
            )
        )
        session.add(SyncRun(kind="seller_health", target_type="seller", target_id=PHONE))
        task_id = enqueue(session, "seller_sync", {"phone": PHONE}).id

    response = client.delete(BASE, headers=CSRF)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["deleted"] == PHONE
    assert body["session_file"] == "quarantined"
    assert body["removed"]["conversations"] == 6
    assert body["removed"]["scans"] == 1
    assert body["removed"]["buyer_messages"] == 1
    assert body["removed"]["buyer_books"] == 1
    assert body["removed"]["sync_runs"] >= 1  # the scan's own run, and the one above
    assert body["removed"]["tasks"] == 1

    assert client.get(BASE).status_code == 404
    assert client.get("/api/v1/sellers").json() == []
    with session_scope() as session:
        assert _count(session, AccountConversation) == 0
        assert _count(session, ConversationScan) == 0
        assert _count(session, BuyerMessage) == 0
        assert _count(session, BuyerBalanceRow) == 0
        post = session.scalar(select(BuyerChannelPost))
        assert post is not None
        assert post.seller_account_id is None  # the feed's record stays; the pointer goes
        assert session.get(Task, task_id).state == TaskState.DEAD
        audited = session.scalar(select(AuditEvent).where(AuditEvent.action == "seller.deleted"))
        assert audited is not None

    # The session file is quarantined, not destroyed; the photo is just a cache.
    assert not session_file.exists()
    assert not photo.exists()
    kept = list((data_dir / "quarantine" / "seller_session").glob(f"{PHONE}-*.session"))
    assert len(kept) == 1
    assert kept[0].read_bytes() == b"not a real session"
    assert fake_gateway.logged_out == []


def test_delete_refuses_while_a_sale_runs_through_the_account(client, fake_gateway) -> None:
    _connect()
    _unlock(client)
    with session_scope() as session:
        seller = session.scalar(select(SellerAccount).where(SellerAccount.phone == PHONE))
        buyer = Buyer(
            key="testbuyer", display_name="Test buyer", bot_handle="@test_bot", peer_id=555
        )
        session.add(buyer)
        session.flush()
        session.add(
            SellRun(
                buyer_id=buyer.id,
                seller_account_id=seller.id,
                state=RunState.RUNNING,
                dry_run=True,
            )
        )

    response = client.delete(BASE, headers=CSRF)
    assert response.status_code == 409, response.text
    assert "still using" in response.json()["detail"]
    assert client.get(BASE).status_code == 200


def test_disconnect_keeps_the_record_under_its_own_verb(client, fake_gateway) -> None:
    _connect()
    _unlock(client)
    assert client.post(f"{BASE}/disconnect", headers=CSRF).json() == {"disconnected": PHONE}
    rows = client.get("/api/v1/sellers").json()
    assert len(rows) == 1
    assert rows[0]["state"] == "needs_reconnect"


# ------------------------------------------------------------------ the adapter


class UserStatusOffline:
    def __init__(self, was_online: datetime) -> None:
        self.was_online = was_online


class UserStatusRecently:
    pass


class UserProfilePhoto:
    pass


class ChatPhotoEmpty:
    pass


def test_the_adapter_reads_the_details_off_a_telethon_dialog() -> None:
    """Stand-ins with Telethon's attribute names and class names — the adapter reads by
    ``getattr`` and by ``type(...).__name__``, so this is exactly the surface it touches."""
    seen = datetime(2026, 8, 30, 10, 0, tzinfo=UTC)
    person = SimpleNamespace(
        id=42,
        first_name="Ana",
        last_name="Sá",
        username="ana",
        phone="351900000000",
        bot=False,
        verified=True,
        premium=True,
        contact=True,
        mutual_contact=False,
        deleted=False,
        support=False,
        scam=False,
        fake=False,
        restricted=False,
        restriction_reason=[],
        status=UserStatusOffline(seen),
        photo=UserProfilePhoto(),
    )
    dialog = SimpleNamespace(
        entity=person,
        is_user=True,
        is_group=False,
        is_channel=False,
        name="Ana Sá",
        archived=False,
        pinned=True,
        date=seen,
        unread_count=3,
        unread_mentions_count=2,
        dialog=SimpleNamespace(
            notify_settings=SimpleNamespace(mute_until=datetime(2038, 1, 19, tzinfo=UTC)),
            unread_reactions_count=1,
            top_message=77,
        ),
        message=SimpleNamespace(id=77, out=True),
        draft=SimpleNamespace(is_empty=False),
    )
    meta = _dialog_to_meta(dialog)
    assert meta.is_user and not meta.is_bot
    assert meta.verified
    assert meta.title == "Ana Sá"
    detail = meta.details
    assert (detail.first_name, detail.last_name, detail.phone) == ("Ana", "Sá", "351900000000")
    assert detail.is_premium and detail.is_contact and not detail.is_mutual_contact
    assert detail.has_photo
    assert detail.last_seen == "2026-08-30T10:00:00.000Z"
    assert detail.mute_until is not None and detail.mute_until.year == 2038
    assert (detail.unread_mentions, detail.unread_reactions, detail.last_message_id) == (2, 1, 77)
    assert detail.last_message_outgoing is True
    assert detail.has_draft
    assert detail.chat_kind == ""
    assert detail.as_dict()["mute_until"] == "2038-01-19T00:00:00.000Z"

    forum = SimpleNamespace(
        id=7,
        title="Sellers",
        username="sellers",
        megagroup=True,
        forum=True,
        gigagroup=False,
        broadcast=False,
        creator=False,
        admin_rights=SimpleNamespace(),
        left=False,
        has_link=False,
        noforwards=True,
        slowmode_enabled=True,
        date=datetime(2024, 5, 1, tzinfo=UTC),
        participants_count=1200,
        verified=False,
        photo=ChatPhotoEmpty(),
    )
    dialog = SimpleNamespace(
        entity=forum,
        is_user=False,
        is_group=True,
        is_channel=True,
        name="Sellers",
        archived=True,
        pinned=False,
        date=None,
        unread_count=0,
        unread_mentions_count=0,
        dialog=SimpleNamespace(
            notify_settings=SimpleNamespace(mute_until=None),
            unread_reactions_count=0,
            top_message=5,
        ),
        message=None,
        draft=None,
    )
    meta = _dialog_to_meta(dialog)
    assert meta.is_supergroup and not meta.is_channel and not meta.is_group
    assert meta.participants == 1200
    detail = meta.details
    assert detail.chat_kind == "forum"
    assert detail.is_admin and not detail.is_creator
    assert detail.protected_content and detail.slow_mode
    assert not detail.has_photo
    assert detail.joined_at is not None and detail.joined_at.year == 2024
    assert detail.last_seen == "" and detail.phone == ""
    assert detail.last_message_id == 5 and detail.last_message_outgoing is None
    assert detail.mute_until is None and not detail.has_draft

    # The bare minimum Telegram ever returns still maps, with nothing invented.
    bare = SimpleNamespace(entity=SimpleNamespace(id=1, status=UserStatusRecently()), is_user=True)
    meta = _dialog_to_meta(bare)
    assert meta.details.last_seen == "recently"
    assert meta.details.has_photo is False
    assert meta.details.as_dict()["joined_at"] is None
