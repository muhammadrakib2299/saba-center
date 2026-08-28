"""Phase 1 — import state & failure handling regressions.

Two bugs this file pins, both found in the audit (`Reports/import_module.md`):

* A scan with ``verify_after=false`` could never report ``done`` — the report modal
  polled forever. The run row now records the operator's intent, and ``scan_status``
  reports ``verification_skipped`` with ``done=true``.
* A fatal import failure left ``ImportRun`` forever unfinished with no error. The
  importer now persists a sanitized ``error`` and ``finished_at`` before re-raising,
  while per-item transactions already committed stay committed.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from app.server.domain.states import ImportItemOutcome
from app.server.infra.db import session_scope
from app.server.infra.models import Account, ImportItem, ImportRun
from app.server.infra.telegram import VerifyOutcome, set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.services import importing
from app.server.services.importing import Importer, scan_status, schedule_scan
from app.server.worker import run_once
from tests.conftest import TEST_PASSPHRASE, make_pair

CSRF = {"X-Requested-With": "tg-sell"}
PHONE_A = "2385912118"  # +238 Cape Verde
PHONE_B = "34643850914"  # +34 Spain
PHONE_C = "963992400915"  # +963 Syria


@pytest.fixture()
def gateway(data_dir: Path):
    fake = FakeGateway()
    set_gateway(fake)
    yield fake
    set_gateway(None)


def _unlock(client) -> None:
    assert (
        client.post(
            "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF
        ).status_code
        == 200
    )


def _run_row(import_id: int) -> ImportRun:
    with session_scope() as session:
        row = session.get(ImportRun, import_id)
        assert row is not None
        return row


# ------------------------------------------------------------------ success path


def test_a_successful_import_records_completed_and_the_operators_intent(
    data_dir: Path, tmp_path: Path
) -> None:
    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)

    report = Importer().run(source, note="baseline", verify_after=True, check_proxies=True)

    row = _run_row(report.import_id)
    assert row.status == "completed"
    assert row.error is None
    assert row.finished_at is not None
    assert row.verify_after is True
    assert row.check_proxies is True


# ----------------------------------------------------- verification-enabled scan


def test_scan_waits_while_verification_tasks_are_pending_then_finishes(
    data_dir: Path, tmp_path: Path, gateway: FakeGateway
) -> None:
    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)
    report = Importer().run(source, verify_after=True, check_proxies=False)

    with session_scope() as session:
        scheduled = schedule_scan(session, report.import_id, verify=True, proxies=False)
        status = scan_status(session, report.import_id)
    assert scheduled["verify_queued"] == 1
    assert status["verification_skipped"] is False
    assert status["done"] is False, "a queued proof-of-sign-in means the scan is not done"
    assert (status["total"], status["pending"]) == (1, 1)

    gateway.set_account(PHONE_A, outcome=VerifyOutcome.ALIVE)
    while run_once():
        pass

    with session_scope() as session:
        status = scan_status(session, report.import_id)
    assert status["done"] is True
    assert status["verification_skipped"] is False
    assert status["checked"] == 1 and status["pending"] == 0
    assert status["outcomes"] == {"alive": 1}


# ---------------------------------------------------- verification-disabled scan


def test_scan_reports_skipped_and_done_when_verification_was_disabled(
    data_dir: Path, tmp_path: Path
) -> None:
    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)
    report = Importer().run(source, verify_after=False, check_proxies=False)

    with session_scope() as session:
        status = scan_status(session, report.import_id)

    assert status["verification_skipped"] is True
    assert status["done"] is True
    assert status["pending"] == 0 and status["checked"] == 0


def test_scan_again_on_a_skipped_import_queues_real_verification(
    data_dir: Path, tmp_path: Path, gateway: FakeGateway
) -> None:
    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)
    report = Importer().run(source, verify_after=False, check_proxies=False)

    with session_scope() as session:
        schedule_scan(session, report.import_id, verify=True, proxies=False, rerun=True)
        status = scan_status(session, report.import_id)

    assert status["verification_skipped"] is False, "a rescan queues tasks, so it is not skipped"
    assert status["done"] is False


# --------------------------------------------------------- fatal failure handling


def test_a_fatal_import_failure_persists_error_and_finished_at(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)

    def broken_scan(_root: Path):
        raise OSError("the delivery folder vanished")

    monkeypatch.setattr(importing, "scan", broken_scan)

    with pytest.raises(OSError):
        Importer().run(source)

    with session_scope() as session:
        row = session.scalar(select(ImportRun))
        assert row is not None
        assert row.status == "failed"
        assert "delivery folder vanished" in (row.error or "")
        assert row.finished_at is not None
        # No partial item rows were invented for a run that never scanned anything.
        assert session.scalar(select(ImportItem)) is None


def test_a_fatal_failure_does_not_erase_committed_per_item_results(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Per-item transactions are the core import guarantee: a mid-run catastrophe keeps
    every pair that was already committed."""
    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)
    make_pair(source, PHONE_B)
    make_pair(source, PHONE_C)

    original = Importer._process

    def flaky(self, session, import_id, cand):
        if cand.stem == PHONE_B:
            raise RuntimeError("boom on the second pair")
        return original(self, session, import_id, cand)

    monkeypatch.setattr(Importer, "_process", flaky)

    report = Importer().run(source)

    # The failing pair is quarantined, the other two are imported, counts reconcile.
    assert (report.imported, report.quarantined) == (2, 1)
    assert report.reconciles

    with session_scope() as session:
        phones = {a.phone for a in session.scalars(select(Account))}
        assert phones == {PHONE_A, PHONE_C}
        failed = session.scalar(
            select(ImportItem).where(ImportItem.outcome == ImportItemOutcome.QUARANTINED)
        )
        assert failed is not None and "boom on the second pair" in (failed.detail or "")


# --------------------------------------------------------------- API end to end


def test_the_import_route_verifies_even_when_asked_not_to(
    gateway: FakeGateway, client, tmp_path: Path
) -> None:
    """The full pipeline is not optional any more.

    The three switches were removed from the screen and forced on in the backend: a
    half-checked import is a half-trusted account. So a request that *asks* to skip
    verification is honoured by ignoring it — a verify task is queued regardless, and the
    scan never reports ``verification_skipped``. (``schedule_scan(verify=False)`` still exists
    for the internal callers that need it; the operator's import route is simply not one.)
    """
    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)
    _unlock(client)

    accepted = client.post(
        "/api/v1/imports",
        json={"source_path": str(source), "verify_after": False, "check_proxies": False},
        headers=CSRF,
    )
    assert accepted.status_code == 202
    assert run_once() is True  # the import itself
    assert run_once() is True  # a verify task was queued despite verify_after=False

    import_id = client.get(f"/api/v1/tasks/{accepted.json()['id']}").json()["result"]["import_id"]
    scan = client.get(f"/api/v1/imports/{import_id}/scan").json()
    assert scan["verification_skipped"] is False, "the route forces verification on"

    report = client.get(f"/api/v1/imports/{import_id}/report").json()
    assert report["status"] == "completed"
    assert report["error"] is None


def test_failed_import_is_visible_in_history_and_report(
    data_dir: Path, client, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)
    _unlock(client)

    def broken_scan(_root: Path):
        raise OSError("the delivery folder vanished")

    monkeypatch.setattr(importing, "scan", broken_scan)

    accepted = client.post("/api/v1/imports", json={"source_path": str(source)}, headers=CSRF)
    assert accepted.status_code == 202
    assert run_once() is True  # the import attempt fails and is recorded

    # The task retries the attempt; the run row created by the first attempt is failed.
    history = client.get("/api/v1/imports").json()
    assert len(history) >= 1
    failed = next(row for row in history if row["status"] == "failed")

    report = client.get(f"/api/v1/imports/{failed['id']}/report").json()
    assert report["status"] == "failed"
    assert "delivery folder vanished" in (report["error"] or "")
