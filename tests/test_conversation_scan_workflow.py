"""Phase 7 — conversation scan API + worker.

End-to-end through the fake gateway: enqueue via the API, drive the worker, assert the
scan row, counts and per-conversation rows. Also idempotency (a retried task reuses the
same scan row and replaces its detail rows) and failure persistence (scan FAILED + error,
without touching other accounts).
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select

from app.server.domain.states import ConversationScanStatus
from app.server.infra.db import session_scope
from app.server.infra.models import Account, AccountConversation, ConversationScan, Task
from app.server.infra.telegram import set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.infra.telegram.gateway import DialogMeta
from app.server.services import conversations
from app.server.services.conversations import run_scan
from app.server.services.importing import Importer
from app.server.worker import enqueue, run_once
from tests.conftest import TEST_PASSPHRASE, make_pair

PHONE_A = "2385912118"
PHONE_B = "2385912119"
CSRF = {"X-Requested-With": "tg-sell"}


def _import(data_dir: Path, tmp_path: Path, phones: list[str]) -> FakeGateway:
    fake = FakeGateway()
    set_gateway(fake)
    source = tmp_path / "delivery"
    for phone in phones:
        make_pair(source, phone)
    Importer().run(source)
    return fake


def _unlock(client) -> None:
    assert (
        client.post(
            "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF
        ).status_code
        == 200
    )


def _six_conversations() -> list[DialogMeta]:
    def meta(peer_id: int, **kwargs) -> DialogMeta:
        fields: dict = {"peer_id": peer_id}
        fields.update(kwargs)
        return DialogMeta(**fields)

    return [
        meta(1, is_user=True),
        meta(2, is_user=True, is_bot=True),
        meta(3, is_group=True),
        meta(4, is_supergroup=True),
        meta(5, is_channel=True),
        meta(6),
    ]


def test_scan_end_to_end_through_the_api_and_worker(data_dir: Path, tmp_path: Path, client) -> None:
    fake = _import(data_dir, tmp_path, [PHONE_A])
    try:
        fake.set_account(PHONE_A, conversations=_six_conversations())
        _unlock(client)

        accepted = client.post(
            f"/api/v1/accounts/{PHONE_A}/conversation-scan",
            json={"store_details": True},
            headers=CSRF,
        )
        assert accepted.status_code == 202

        # Pending until the worker runs it.
        pending = client.get(f"/api/v1/accounts/{PHONE_A}/conversation-scan").json()
        assert pending["status"] == "pending"

        for _ in range(20):
            if not run_once():
                break

        scan = client.get(f"/api/v1/accounts/{PHONE_A}/conversation-scan").json()
        assert scan["status"] == "completed"
        assert scan["total_conversations"] == 6
        assert (scan["person_count"], scan["bot_count"], scan["group_count"]) == (1, 1, 1)
        assert (scan["supergroup_count"], scan["channel_count"], scan["unknown_count"]) == (
            1,
            1,
            1,
        )
        assert scan["error"] is None
        assert scan["finished_at"] is not None

        rows = client.get(f"/api/v1/accounts/{PHONE_A}/conversations").json()
        assert len(rows) == 6
        kinds = sorted(row["conversation_type"] for row in rows)
        assert kinds == ["bot", "channel", "group", "person", "supergroup", "unknown"]
        assert all(row["external_conversation_id"] is not None for row in rows)
    finally:
        set_gateway(None)


def test_double_click_is_a_conflict_and_creates_no_second_task(
    data_dir: Path, tmp_path: Path, client
) -> None:
    fake = _import(data_dir, tmp_path, [PHONE_A])
    try:
        fake.set_account(PHONE_A, conversations=_six_conversations())
        _unlock(client)

        first = client.post(f"/api/v1/accounts/{PHONE_A}/conversation-scan", json={}, headers=CSRF)
        second = client.post(f"/api/v1/accounts/{PHONE_A}/conversation-scan", json={}, headers=CSRF)
        assert first.status_code == 202
        assert second.status_code == 409

        with session_scope() as session:
            tasks = session.scalars(select(Task).where(Task.kind == "conversation_scan")).all()
            assert len(tasks) == 1

        # Startup also queues housekeeping tasks; drive the worker until our scan finishes.
        for _ in range(20):
            if not run_once():
                break
        scan = client.get(f"/api/v1/accounts/{PHONE_A}/conversation-scan").json()
        assert scan["status"] == "completed"

        # A finished scan no longer blocks a fresh one.
        third = client.post(f"/api/v1/accounts/{PHONE_A}/conversation-scan", json={}, headers=CSRF)
        assert third.status_code == 202
    finally:
        set_gateway(None)


def test_retried_task_reuses_the_same_scan_row_and_replaces_its_details(
    data_dir: Path, tmp_path: Path
) -> None:
    fake = _import(data_dir, tmp_path, [PHONE_A])
    try:
        fake.set_account(PHONE_A, conversations=_six_conversations())
        with session_scope() as session:
            account = session.scalar(select(Account).where(Account.phone == PHONE_A))
            assert account is not None
            scan = conversations.create_scan(session, account.id)
            scan_id = scan.id

        import asyncio

        asyncio.run(run_scan(scan_id, store_details=True))
        asyncio.run(run_scan(scan_id, store_details=True))  # the retry

        with session_scope() as session:
            scan = session.get(ConversationScan, scan_id)
            assert scan is not None and scan.status is ConversationScanStatus.COMPLETED
            rows = session.scalars(
                select(AccountConversation).where(AccountConversation.scan_id == scan_id)
            ).all()
            assert len(rows) == 6  # replaced, not doubled
    finally:
        set_gateway(None)


def test_a_dead_session_scan_is_terminal_and_does_not_retry(
    data_dir: Path, tmp_path: Path, monkeypatch
) -> None:
    """[Q17], observed in the real import test: an account answers `whoami` during verification,
    then its separate conversation scan opens a second connection and Telegram reports
    *"The key is not registered"* — the fragile session died between the two connections.

    Retrying re-dials and re-stresses a dead account for nothing, so the error is terminal:
    ``run_scan`` records the failure and *returns* (the worker marks the task done) instead of
    raising (which would burn all three attempts).
    """
    import asyncio

    fake = _import(data_dir, tmp_path, [PHONE_A])
    try:
        fake.set_account(PHONE_A, conversations=_six_conversations())

        from app.server.infra.telegram.fake import FakeAccountSession

        async def dead_dialogs(self, limit: int = 500):
            raise RuntimeError(
                "The key is not registered in the system (caused by GetDialogsRequest)"
            )

        monkeypatch.setattr(FakeAccountSession, "dialogs", dead_dialogs)

        with session_scope() as session:
            account = session.scalar(select(Account).where(Account.phone == PHONE_A))
            assert account is not None
            scan = conversations.create_scan(session, account.id)
            scan_id = scan.id

        # Terminal errors return rather than raise — this is what stops the worker retrying.
        result = asyncio.run(run_scan(scan_id))
        assert result.get("session_dead") is True

        with session_scope() as session:
            row = session.get(ConversationScan, scan_id)
            assert row is not None
            assert row.status is ConversationScanStatus.FAILED
            assert "key is not registered" in (row.error or "").lower()
    finally:
        set_gateway(None)


def test_scan_failure_persists_status_and_error_without_touching_other_accounts(
    data_dir: Path, tmp_path: Path
) -> None:
    fake = _import(data_dir, tmp_path, [PHONE_A, PHONE_B])
    try:
        fake.set_account(PHONE_A, conversations=_six_conversations())
        fake.set_account(PHONE_B, conversations=_six_conversations())
        with session_scope() as session:
            account_a = session.scalar(select(Account).where(Account.phone == PHONE_A))
            account_b = session.scalar(select(Account).where(Account.phone == PHONE_B))
            assert account_a is not None and account_b is not None
            scan_a = conversations.create_scan(session, account_a.id)
            scan_b = conversations.create_scan(session, account_b.id)
            scan_a_id = scan_a.id
            scan_b_id = scan_b.id
            enqueue(session, "conversation_scan", {"scan_id": scan_a_id}, account_id=account_a.id)
            enqueue(session, "conversation_scan", {"scan_id": scan_b_id}, account_id=account_b.id)
            # Sabotage A alone: its API credentials vanish, so its scan must fail without
            # harming B's. (Deleting the account would cascade the scan row away, which is
            # a different path than "the scan itself failed".)
            account_a.api_id = None

        # Drive the worker until both scan rows leave PENDING (startup housekeeping tasks
        # share the same queue).
        for _ in range(30):
            if not run_once():
                break
            with session_scope() as session:
                left = [
                    s.status
                    for s in (
                        session.get(ConversationScan, scan_a_id),
                        session.get(ConversationScan, scan_b_id),
                    )
                    if s is not None and s.status is ConversationScanStatus.PENDING
                ]
            if not left:
                break

        with session_scope() as session:
            scan_a = session.get(ConversationScan, scan_a_id)
            assert scan_a is not None
            assert scan_a.status is ConversationScanStatus.FAILED
            assert scan_a.error
            assert scan_a.finished_at is not None

            scan_b = session.get(ConversationScan, scan_b_id)
            assert scan_b is not None
            # B's scan completed even though A's failed — one account's loss never becomes
            # another account's problem.
            assert scan_b.status is ConversationScanStatus.COMPLETED
    finally:
        set_gateway(None)


def test_scan_api_contract_before_any_scan(data_dir: Path, tmp_path: Path, client) -> None:
    _import(data_dir, tmp_path, [PHONE_A])
    try:
        _unlock(client)
        missing = client.get(f"/api/v1/accounts/{PHONE_A}/conversation-scan")
        assert missing.status_code == 404
        assert client.get(f"/api/v1/accounts/{PHONE_A}/conversations").json() == []
    finally:
        set_gateway(None)
