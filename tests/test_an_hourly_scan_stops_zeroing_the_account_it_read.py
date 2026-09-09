"""An hourly scan stops zeroing the account it just read (§197).

A connected account holding 89 chats showed **Chats 0 · Bots 0 · Groups 0 · Channels 0** on
both profile screens, no count on the Conversations tab, *0 conversations* in the accounts
header, and a delete dialog that promised *its 0 scanned conversations* would go.

Three faults, one after the other:

1. the hourly rescan asked for ``store_details=False``, so it wrote no conversation rows;
2. ``refresh_seller_dialogs`` counted rows *of that scan*, found none, and wrote seven
   zeros over counts an earlier scan had got right;
3. ``SellerOut.conversations`` read that same zeroed blob, because the ``conversations_total``
   parameter meant to carry the real count was never passed by anybody.

The scan's own tally columns were right the whole time. These tests hold each fault shut.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from app.server import worker
from app.server.domain.states import ConversationScanStatus, ConversationType
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import (
    AccountConversation,
    ConversationScan,
    SellerAccount,
    Task,
)
from app.server.services import conversations
from tests.conftest import TEST_PASSPHRASE

CSRF = {"X-Requested-With": "tg-sell"}
PHONE = "447700900123"


def _unlock(client) -> None:
    response = client.post(
        "/api/v1/auth/unlock",
        json={"passphrase": TEST_PASSPHRASE},
        headers=CSRF,
    )
    assert response.status_code in (200, 204), response.text


def _connect(session, phone: str = PHONE, **kwargs) -> SellerAccount:
    row = SellerAccount(
        phone=phone, **{"authorized": True, "active": True, "label": "op", **kwargs}
    )
    session.add(row)
    session.flush()
    return row


def _scan(session, seller, *, rows: list[tuple[str, int]], store_rows: bool) -> ConversationScan:
    """A completed scan of `rows`, which keeps its per-conversation rows only if asked."""
    kinds = [kind for kind, _ in rows]
    scan = ConversationScan(
        seller_account_id=seller.id,
        status=ConversationScanStatus.COMPLETED,
        total_conversations=len(rows),
        person_count=kinds.count("person"),
        bot_count=kinds.count("bot"),
        group_count=kinds.count("group"),
        supergroup_count=kinds.count("supergroup"),
        channel_count=kinds.count("channel"),
        finished_at=utcnow(),
    )
    session.add(scan)
    session.flush()
    if store_rows:
        for kind, peer in rows:
            session.add(
                AccountConversation(
                    seller_account_id=seller.id,
                    scan_id=scan.id,
                    external_conversation_id=peer,
                    conversation_type=ConversationType(kind),
                    title=f"chat {peer}",
                    unread_count=0,
                )
            )
        session.flush()
    return scan


# ------------------------------------------------- 1. the counts survive a details-less scan


def test_a_scan_that_kept_no_rows_still_reports_what_it_counted(data_dir) -> None:
    """The failure exactly as it stood: a real scan, no rows, seven zeros written."""
    with session_scope() as session:
        seller = _connect(session)
        detailed = _scan(
            session,
            seller,
            rows=[("bot", 1), ("bot", 2), ("person", 3), ("channel", 4), ("supergroup", 5)],
            store_rows=True,
        )
        first = conversations.refresh_seller_dialogs(session, detailed.id)
        assert first == {
            "total": 5,
            "private": 1,
            "bots": 2,
            "groups": 1,
            "channels": 1,
            "archived": 0,
            "unread": 0,
            "unread_chats": 0,
        }

        # An hour later the same 5 chats are re-read by a scan that keeps no rows.
        light = _scan(
            session,
            seller,
            rows=[("bot", 1), ("bot", 2), ("person", 3), ("channel", 4), ("supergroup", 5)],
            store_rows=False,
        )
        second = conversations.refresh_seller_dialogs(session, light.id)

        assert second is not None
        assert second["total"] == 5, "the scan counted 5; the card must not say 0"
        assert (second["bots"], second["private"], second["groups"], second["channels"]) == (
            2,
            1,
            1,
            1,
        )
        assert seller.dialogs == second


def test_unread_and_archived_are_kept_rather_than_reset_to_zero(data_dir) -> None:
    """Neither has a column on the scan, so a details-less scan cannot know them.

    Writing 0 would read as *nothing is unread*, which is a different claim from *not
    counted this time*.
    """
    with session_scope() as session:
        seller = _connect(session)
        seller.dialogs = {"total": 3, "archived": 2, "unread": 40}
        light = _scan(session, seller, rows=[("bot", 1), ("bot", 2), ("bot", 3)], store_rows=False)
        after = conversations.refresh_seller_dialogs(session, light.id)

    assert after is not None
    assert (after["archived"], after["unread"]) == (2, 40)
    assert after["bots"] == 3


def test_an_account_with_no_chats_at_all_still_reads_zero(data_dir) -> None:
    """The one case where seven zeros is the true answer."""
    with session_scope() as session:
        seller = _connect(session)
        seller.dialogs = {"total": 9, "bots": 4, "unread": 1}
        empty = _scan(session, seller, rows=[], store_rows=True)
        after = conversations.refresh_seller_dialogs(session, empty.id)

    assert after == {
        "total": 0,
        "private": 0,
        "bots": 0,
        "groups": 0,
        "channels": 0,
        "archived": 0,
        "unread": 0,
        "unread_chats": 0,
    }


# ------------------------------------------------------- 2. the hourly pass keeps what it reads


def test_the_hourly_rescan_asks_for_the_rows_it_is_the_only_thing_that_refreshes(
    data_dir,
) -> None:
    """It is the only pass that refreshes the table, the export and the picker."""
    with session_scope() as session:
        _connect(session)

    assert worker._seller_conversation_rescan({}) == {"queued": [PHONE]}

    with session_scope() as session:
        task = session.scalars(select(Task).where(Task.kind == "seller_conversation_scan")).one()
        assert task.payload["store_details"] is True


# ------------------------------------------------- 3. `conversations` counts the rows, not a blob


def test_the_conversation_count_is_the_rows_that_exist(client, data_dir) -> None:
    """What the tab badge shows, and what the delete dialog promises will go."""
    _unlock(client)
    with session_scope() as session:
        seller = _connect(session)
        _scan(
            session,
            seller,
            rows=[("bot", 1), ("channel", 2), ("person", 3), ("group", 4)],
            store_rows=True,
        )
        # The blob is deliberately left stale: the count must not come from it.
        seller.dialogs = {"total": 0, "bots": 0, "groups": 0, "channels": 0}

    body = client.get(f"/api/v1/sellers/{PHONE}").json()
    assert body["conversations"] == 4, "counted off the stored rows, not the snapshot"

    listed = client.get("/api/v1/sellers").json()
    assert [row["conversations"] for row in listed] == [4], "the list page counts the same way"


def test_an_account_that_was_never_scanned_counts_nothing(client, data_dir) -> None:
    _unlock(client)
    with session_scope() as session:
        _connect(session)
    assert client.get(f"/api/v1/sellers/{PHONE}").json()["conversations"] == 0


# ------------------------------------------------------------------ the chat list opens on today


def test_the_conversation_list_opens_on_the_newest_chat(data_dir) -> None:
    """Rows arrive in Telegram's newest-first order, so `id DESC` opened it on 2020."""
    now = utcnow()
    with session_scope() as session:
        seller = _connect(session)
        scan = ConversationScan(
            seller_account_id=seller.id, status=ConversationScanStatus.COMPLETED
        )
        session.add(scan)
        session.flush()
        # Inserted newest-first, exactly as `iter_dialogs` yields them.
        for offset, title in enumerate(["today", "last week", "last year", "2020"]):
            session.add(
                AccountConversation(
                    seller_account_id=seller.id,
                    scan_id=scan.id,
                    external_conversation_id=100 + offset,
                    conversation_type=ConversationType.BOT,
                    title=title,
                    last_activity_at=now - timedelta(days=[0, 7, 365, 2273][offset]),
                )
            )
        # A chat with nothing recorded belongs at the bottom, not the top.
        session.add(
            AccountConversation(
                seller_account_id=seller.id,
                scan_id=scan.id,
                external_conversation_id=999,
                conversation_type=ConversationType.BOT,
                title="never active",
                last_activity_at=None,
            )
        )
        session.flush()

        rows, total = conversations.page_seller_conversations(session, seller.id)
        assert total == 5
        assert [row.title for row in rows] == [
            "today",
            "last week",
            "last year",
            "2020",
            "never active",
        ]

        # The export tells the same story as the screen.
        exported = conversations.all_conversations(session, seller_account_id=seller.id)
        assert [row.title for row in exported] == [row.title for row in rows]


# --------------------------------------------- the picker can read the record instead of Telegram


def test_the_reachable_list_comes_off_the_record(client, data_dir) -> None:
    """Opening a tab must not dial Telegram for a list the scan already wrote down."""
    _unlock(client)
    with session_scope() as session:
        seller = _connect(session)
        scan = ConversationScan(
            seller_account_id=seller.id, status=ConversationScanStatus.COMPLETED
        )
        session.add(scan)
        session.flush()
        rows = [
            ("bot", 1, "a bot", "abot", None),
            ("channel", 2, "a channel", "achan", 900),
            ("supergroup", 3, "a supergroup", None, 50),
            ("group", 4, "a group", None, 8),
            ("person", 5, "a person", "someone", None),
        ]
        for kind, peer, title, username, members in rows:
            session.add(
                AccountConversation(
                    seller_account_id=seller.id,
                    scan_id=scan.id,
                    external_conversation_id=peer,
                    conversation_type=ConversationType(kind),
                    title=title,
                    username=username,
                    member_count=members,
                )
            )
        session.flush()

    body = client.get(f"/api/v1/sellers/{PHONE}/reachable").json()

    assert [row["title"] for row in body] == [
        "a bot",
        "a channel",
        "a supergroup",
        "a group",
    ], "bots, then channels, then groups by size — and never a private chat"
    assert [row["kind"] for row in body] == ["bot", "channel", "group", "group"]
    assert body[0]["peer_id"] == 1 and body[1]["participants"] == 900
