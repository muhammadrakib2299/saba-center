"""Phase 5 — conversation scan foundation.

Models, enums, migration and the API contract — no Telegram scanning yet. An import must
never fail because a conversation scan fails, so this workflow is deliberately separate
from the import pipeline. No message content is ever stored.
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.server.api.schemas import AccountConversationOut, ConversationScanOut
from app.server.domain.states import ConversationScanStatus, ConversationType
from app.server.infra.db import session_scope
from app.server.infra.models import Account, AccountConversation, ConversationScan


def _account() -> Account:
    return Account(phone="2385912118", vault_path="data/vault/accounts/2385912118")


def test_scan_and_conversation_rows_round_trip(data_dir) -> None:
    with session_scope() as session:
        account = _account()
        session.add(account)
        session.flush()

        scan = ConversationScan(account_id=account.id)
        session.add(scan)
        session.flush()

        session.add_all(
            [
                AccountConversation(
                    account_id=account.id,
                    scan_id=scan.id,
                    external_conversation_id=111,
                    conversation_type=ConversationType.PERSON,
                    title="Custódio",
                    username="custodio",
                    is_pinned=True,
                ),
                AccountConversation(
                    account_id=account.id,
                    scan_id=scan.id,
                    external_conversation_id=222,
                    conversation_type=ConversationType.BOT,
                    title="A price bot",
                    username="price_bot",
                    is_archived=True,
                ),
                AccountConversation(
                    account_id=account.id,
                    scan_id=scan.id,
                    conversation_type=ConversationType.UNKNOWN,
                    title="unknown entity",
                ),
            ]
        )
        session.flush()
        scan_id = scan.id
        account_id = account.id

    with session_scope() as session:
        stored = session.get(ConversationScan, scan_id)
        assert stored is not None
        assert stored.status is ConversationScanStatus.PENDING
        assert stored.status.value == "pending"
        assert stored.account_id == account_id

        rows = session.query(AccountConversation).filter_by(scan_id=scan_id).all()
        assert len(rows) == 3
        by_type = {row.conversation_type: row for row in rows}
        assert set(by_type) == {
            ConversationType.PERSON,
            ConversationType.BOT,
            ConversationType.UNKNOWN,
        }
        assert by_type[ConversationType.PERSON].is_pinned is True
        assert by_type[ConversationType.BOT].is_archived is True
        assert by_type[ConversationType.UNKNOWN].external_conversation_id is None


def test_enum_values_match_the_vocabulary() -> None:
    assert [s.value for s in ConversationScanStatus] == [
        "pending",
        "running",
        "completed",
        "failed",
        "cancelled",
    ]
    assert [t.value for t in ConversationType] == [
        "person",
        "bot",
        "group",
        "supergroup",
        "channel",
        "unknown",
    ]


def test_schemas_validate_from_model_rows(data_dir) -> None:
    with session_scope() as session:
        account = _account()
        session.add(account)
        session.flush()
        scan = ConversationScan(
            account_id=account.id,
            status=ConversationScanStatus.COMPLETED,
            total_conversations=5,
            person_count=3,
            bot_count=1,
            channel_count=1,
            finished_at=datetime.now(UTC),
        )
        session.add(scan)
        session.flush()
        row = AccountConversation(
            account_id=account.id,
            scan_id=scan.id,
            external_conversation_id=777000,
            conversation_type=ConversationType.BOT,
            title="Telegram",
            username="",
        )
        session.add(row)
        session.flush()

        scan_out = ConversationScanOut.model_validate(scan)
        row_out = AccountConversationOut.model_validate(row)

    assert scan_out.status == "completed"
    assert (scan_out.person_count, scan_out.bot_count, scan_out.channel_count) == (3, 1, 1)
    assert row_out.conversation_type == "bot"
    assert row_out.external_conversation_id == 777000


def test_no_message_content_columns_exist() -> None:
    """The global rule: never collect or store conversation/message content."""
    forbidden = ("message", "content", "body", "text", "transcript")
    for model in (ConversationScan, AccountConversation):
        columns = {column.name.lower() for column in model.__table__.columns}
        assert not any(word in name for word in forbidden for name in columns), (
            f"{model.__name__} stores message content: {columns}"
        )


def test_deleting_an_account_removes_its_scans_and_conversations(data_dir) -> None:
    with session_scope() as session:
        account = _account()
        session.add(account)
        session.flush()
        scan = ConversationScan(account_id=account.id)
        session.add(scan)
        session.flush()
        session.add(
            AccountConversation(
                account_id=account.id,
                scan_id=scan.id,
                conversation_type=ConversationType.GROUP,
                title="a group",
            )
        )
        session.flush()
        account_id = account.id
        scan_id = scan.id

    with session_scope() as session:
        stored = session.get(Account, account_id)
        assert stored is not None
        session.delete(stored)

    with session_scope() as session:
        assert session.get(ConversationScan, scan_id) is None
        assert session.query(AccountConversation).filter_by(scan_id=scan_id).count() == 0
