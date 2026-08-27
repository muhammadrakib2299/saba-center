"""Phase 9 — optional import → conversation-scan integration.

The import request may ask that every account which later *proves it signs in* also gets a
conversation-classification scan. The scan is a separate task: a scan failure is a scan
failure, never an import or verification failure.
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select

from app.server.domain.states import ConversationScanStatus
from app.server.infra.db import session_scope
from app.server.infra.models import Account, ConversationScan, Task
from app.server.infra.telegram import set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.infra.telegram.gateway import DialogMeta, VerifyOutcome
from app.server.services.importing import Importer
from app.server.worker import enqueue, run_once
from tests.conftest import TEST_PASSPHRASE, make_pair

PHONE = "2385912118"
CSRF = {"X-Requested-With": "tg-sell"}


def _unlock(client) -> None:
    assert (
        client.post(
            "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF
        ).status_code
        == 200
    )


def _conversations() -> list[DialogMeta]:
    return [
        DialogMeta(peer_id=1, is_user=True),
        DialogMeta(peer_id=2, is_user=True, is_bot=True),
        DialogMeta(peer_id=3, is_channel=True),
    ]


def test_start_import_persists_the_scan_flag_in_the_task_payload(
    data_dir: Path, tmp_path: Path, client
) -> None:
    source = tmp_path / "delivery"
    make_pair(source, PHONE)
    _unlock(client)

    accepted = client.post(
        "/api/v1/imports",
        json={
            "source_path": str(source),
            "verify_after": True,
            "check_proxies": False,
            "scan_conversations": True,
        },
        headers=CSRF,
    )
    assert accepted.status_code == 202

    with session_scope() as session:
        task = session.scalar(select(Task).where(Task.kind == "import_path"))
        assert task is not None
        assert task.payload.get("scan_conversations") is True


def _import_account(tmp_path: Path) -> FakeGateway:
    fake = FakeGateway()
    set_gateway(fake)
    source = tmp_path / "delivery"
    make_pair(source, PHONE)
    Importer().run(source)
    return fake


def _run_worker_until(kind: str, *, present: bool, ticks: int = 30) -> None:
    for _ in range(ticks):
        if not run_once():
            break
        with session_scope() as session:
            count = session.query(Task).filter(Task.kind == kind).count()
        if (count > 0) is present:
            return
    raise AssertionError(f"worker did not reach {kind} present={present}")


def test_alive_account_gets_a_scan_after_verification(data_dir: Path, tmp_path: Path) -> None:
    fake = _import_account(tmp_path)
    try:
        fake.set_account(PHONE, outcome=VerifyOutcome.ALIVE, conversations=_conversations())
        with session_scope() as session:
            account = session.scalar(select(Account).where(Account.phone == PHONE))
            assert account is not None
            enqueue(
                session,
                "verify_account",
                {"phone": PHONE, "scan_conversations": True},
                account_id=account.id,
            )

        _run_worker_until("conversation_scan", present=True)

        # The scan task exists now; let the worker finish it.
        for _ in range(20):
            if not run_once():
                break

        with session_scope() as session:
            scan = session.scalar(select(ConversationScan))
            assert scan is not None
            assert scan.status is ConversationScanStatus.COMPLETED
            assert (
                scan.total_conversations,
                scan.person_count,
                scan.bot_count,
                scan.channel_count,
            ) == (
                3,
                1,
                1,
                1,
            )
    finally:
        set_gateway(None)


def test_dead_account_never_gets_a_scan(data_dir: Path, tmp_path: Path) -> None:
    fake = _import_account(tmp_path)
    try:
        fake.set_account(PHONE, outcome=VerifyOutcome.DEAD, detail="session revoked")
        with session_scope() as session:
            account = session.scalar(select(Account).where(Account.phone == PHONE))
            assert account is not None
            enqueue(
                session,
                "verify_account",
                {"phone": PHONE, "scan_conversations": True},
                account_id=account.id,
            )

        for _ in range(20):
            if not run_once():
                break

        with session_scope() as session:
            assert session.query(ConversationScan).count() == 0
            assert session.query(Task).filter(Task.kind == "conversation_scan").count() == 0
    finally:
        set_gateway(None)


def test_verification_without_the_flag_queues_no_scan(data_dir: Path, tmp_path: Path) -> None:
    fake = _import_account(tmp_path)
    try:
        fake.set_account(PHONE, outcome=VerifyOutcome.ALIVE, conversations=_conversations())
        with session_scope() as session:
            account = session.scalar(select(Account).where(Account.phone == PHONE))
            assert account is not None
            enqueue(session, "verify_account", {"phone": PHONE}, account_id=account.id)

        for _ in range(20):
            if not run_once():
                break

        with session_scope() as session:
            assert session.query(ConversationScan).count() == 0
    finally:
        set_gateway(None)
