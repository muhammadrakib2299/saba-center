"""Phase 10 — cancel, retry and export.

Soft-cancellation of import and conversation-scan tasks, task retry, and the two CSV
exports (import report and per-conversation rows). Cancellation must never delete data:
already-committed per-item results are left exactly as they were.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from sqlalchemy import select

from app.server.domain.states import ConversationScanStatus, TaskState
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import (
    Account,
    AuditEvent,
    ConversationScan,
    ImportRun,
    Task,
)
from app.server.services import conversations
from app.server.services.importing import Importer
from app.server.worker import enqueue
from tests.conftest import TEST_PASSPHRASE, make_pair

PHONE_A = "2385912118"  # +238 Cape Verde
PHONE_B = "34643850914"  # +34 Spain
CSRF = {"X-Requested-With": "tg-sell"}


def _unlock(client) -> None:
    assert (
        client.post(
            "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF
        ).status_code
        == 200
    )


def _import_one(data_dir: Path, tmp_path: Path, phone: str) -> int:
    source = tmp_path / "delivery"
    make_pair(source, phone)
    return Importer().run(source).import_id


# ---------------------------------------------------------------- import cancel


def test_cancel_import_task_closes_the_unfinished_run_row(
    data_dir: Path, tmp_path: Path, client
) -> None:
    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)

    with session_scope() as session:
        run = ImportRun(source_path=str(source), source_kind="folder")
        session.add(run)
        session.flush()
        task = enqueue(
            session,
            "import_path",
            {
                "source_path": str(source),
                "note": None,
                "verify_after": True,
                "check_proxies": True,
                "scan_conversations": False,
            },
        )
        # Keep it PENDING while the test cancels it — the app's own worker loop would
        # otherwise claim and run it before the HTTP call lands.
        task.next_run_at = utcnow() + timedelta(minutes=5)
        task_id = task.id
        run_id = run.id

    _unlock(client)
    cancelled = client.post(f"/api/v1/tasks/{task_id}/cancel", headers=CSRF)
    assert cancelled.status_code == 200
    body = cancelled.json()
    assert body["state"] == "dead"
    assert body["last_error"] == "cancelled by operator"

    with session_scope() as session:
        task = session.get(Task, task_id)
        assert task is not None and task.state is TaskState.DEAD

        run = session.get(ImportRun, run_id)
        assert run is not None
        assert run.finished_at is not None
        assert run.error == "cancelled by operator"

        audit = session.scalar(select(AuditEvent).where(AuditEvent.action == "task.cancelled"))
        assert audit is not None
        assert audit.after == {"kind": "import_path", "state": "dead"}


def test_cancel_refuses_a_non_cancellable_kind(data_dir: Path, client) -> None:
    with session_scope() as session:
        task = enqueue(session, "verify_account", {"phone": PHONE_A})
        task.next_run_at = utcnow() + timedelta(minutes=5)
        task_id = task.id

    _unlock(client)
    refused = client.post(f"/api/v1/tasks/{task_id}/cancel", headers=CSRF)
    assert refused.status_code == 409


def test_cancel_refuses_an_already_done_task(data_dir: Path, client) -> None:
    with session_scope() as session:
        task = enqueue(session, "import_path", {"source_path": "D:/x"})
        task.state = TaskState.DONE
        task_id = task.id

    _unlock(client)
    refused = client.post(f"/api/v1/tasks/{task_id}/cancel", headers=CSRF)
    assert refused.status_code == 409


# ---------------------------------------------------------------- import retry


def test_retry_requeues_a_dead_import_task(data_dir: Path, client) -> None:
    with session_scope() as session:
        task = enqueue(
            session,
            "import_path",
            {"source_path": "D:/x", "verify_after": True, "check_proxies": True},
        )
        task.state = TaskState.DEAD
        task.attempts = 3
        task.last_error = "the vault stayed locked for 1d; giving up on this task"
        task_id = task.id

    _unlock(client)
    retried = client.post(f"/api/v1/tasks/{task_id}/retry", headers=CSRF)
    assert retried.status_code == 200
    body = retried.json()
    assert body["state"] == "pending"
    assert body["attempts"] == 0
    assert body["last_error"] is None

    with session_scope() as session:
        task = session.get(Task, task_id)
        # The app's own worker may have claimed the re-queued task by now; the point is
        # that it is back in the queue, not dead.
        assert task is not None and task.state in (TaskState.PENDING, TaskState.LEASED)


def test_retry_refuses_a_task_that_has_not_failed(data_dir: Path, client) -> None:
    with session_scope() as session:
        task = enqueue(session, "import_path", {"source_path": "D:/x"})
        task_id = task.id

    _unlock(client)
    refused = client.post(f"/api/v1/tasks/{task_id}/retry", headers=CSRF)
    assert refused.status_code == 409


# ------------------------------------------------------------- conversation scan


def _scan_task_pair(data_dir: Path, tmp_path: Path, phone: str) -> tuple[int, int]:
    _import_one(data_dir, tmp_path, phone)
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == phone))
        assert account is not None
        scan = conversations.create_scan(session, account.id)
        task = enqueue(
            session,
            "conversation_scan",
            {"scan_id": scan.id, "store_details": False},
            account_id=account.id,
        )
        # Keep it PENDING while the test cancels it (same reason as the import task).
        task.next_run_at = utcnow() + timedelta(minutes=5)
        return scan.id, task.id


def test_cancel_conversation_scan_task_closes_the_scan_row(
    data_dir: Path, tmp_path: Path, client
) -> None:
    scan_id, task_id = _scan_task_pair(data_dir, tmp_path, PHONE_A)

    _unlock(client)
    cancelled = client.post(f"/api/v1/tasks/{task_id}/cancel", headers=CSRF)
    assert cancelled.status_code == 200

    with session_scope() as session:
        scan = session.get(ConversationScan, scan_id)
        assert scan is not None
        assert scan.status is ConversationScanStatus.CANCELLED
        assert scan.finished_at is not None
        assert scan.error == "cancelled by operator"


def test_cancel_scan_route_closes_scan_and_task(data_dir: Path, tmp_path: Path, client) -> None:
    scan_id, task_id = _scan_task_pair(data_dir, tmp_path, PHONE_A)

    _unlock(client)
    cancelled = client.post(f"/api/v1/accounts/{PHONE_A}/conversation-scan/cancel", headers=CSRF)
    assert cancelled.status_code == 200
    body = cancelled.json()
    assert body["scan_id"] == scan_id
    assert body["task_id"] == task_id
    assert body["status"] == "cancelled"

    with session_scope() as session:
        scan = session.get(ConversationScan, scan_id)
        assert scan is not None and scan.status is ConversationScanStatus.CANCELLED
        task = session.get(Task, task_id)
        assert task is not None and task.state is TaskState.DEAD

        audit = session.scalar(
            select(AuditEvent).where(AuditEvent.action == "conversation_scan.cancelled")
        )
        assert audit is not None


def test_cancel_scan_route_refuses_when_nothing_is_running(
    data_dir: Path, tmp_path: Path, client
) -> None:
    _import_one(data_dir, tmp_path, PHONE_A)
    _unlock(client)
    refused = client.post(f"/api/v1/accounts/{PHONE_A}/conversation-scan/cancel", headers=CSRF)
    assert refused.status_code == 409


# ---------------------------------------------------------------------- exports


def test_import_report_csv_lists_every_artefact_and_errors_only(
    data_dir: Path, tmp_path: Path, client
) -> None:
    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)
    # An orphan sidecar: quarantined, so it appears in the errors-only slice.
    make_pair(source, PHONE_B)
    (source / f"{PHONE_B}.session").unlink()

    import_id = Importer().run(source).import_id

    _unlock(client)
    full = client.get(f"/api/v1/imports/{import_id}/report.csv")
    assert full.status_code == 200
    assert "text/csv" in full.headers["content-type"]
    assert f"import-{import_id}-report.csv" in full.headers["content-disposition"]
    text = full.text
    assert "phone_masked,outcome,detail,country_iso" in text
    assert "imported" in text
    assert "quarantined" in text
    assert PHONE_A not in text  # masked, never the full number

    errors_only = client.get(f"/api/v1/imports/{import_id}/report.csv?errors_only=true")
    assert errors_only.status_code == 200
    assert "imported" not in errors_only.text
    assert "quarantined" in errors_only.text


def test_import_report_csv_404s_for_an_unknown_import(data_dir: Path, client) -> None:
    _unlock(client)
    missing = client.get("/api/v1/imports/999999/report.csv")
    assert missing.status_code == 404
