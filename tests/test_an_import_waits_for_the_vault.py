"""An import that meets a locked vault waits for it — it does not file the delivery as broken.

**Import #28, 2026-09-15**: fifteen good pairs, every one reported *quarantined · unexpected
failure: The vault is locked*, and the run *completed*. The operator re-imported by hand.

Every pair is encrypted into the vault, so a locked one fails every pair — and the importer's
per-pair catch-all (there so a bad file at pair 24 leaves 23 imported) swallowed the
``LockedError`` too. The worker has answered a locked vault with a *deferral* since the same
thing cost 31 verifications (`worker.py`, ``except LockedError``): the attempt is given back and
the task is looked at again a minute later. It never saw this one, because the importer caught
it first.

Three doors, all refusing the same way: the route (a program with a key), the importer (before
a run row exists), and the per-pair loop (the vault closing under a running import).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from app.server.domain.errors import LockedError
from app.server.domain.states import ImportItemOutcome, TaskState
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import ImportItem, ImportRun, Task
from app.server.infra.secrets import secret_box
from app.server.services import auth
from app.server.services.importing import Importer
from app.server.worker import enqueue, run_once
from tests.conftest import TEST_PASSPHRASE, make_pair

CSRF = {"X-Requested-With": "tg-sell"}
A = "2385912118"  # +238 Cape Verde
B = "34643850914"  # +34 Spain

LOCKED = "waiting for the vault to be unlocked"


def _lock() -> None:
    secret_box.lock()


def _reopen() -> None:
    """The fixture's passphrase, through the same KDF a person's unlock uses."""
    with session_scope() as session:
        auth.autounlock_from_settings(session)


def _runs() -> list[ImportRun]:
    with session_scope() as session:
        rows = session.scalars(select(ImportRun)).all()
        for row in rows:
            session.expunge(row)
        return rows


# ------------------------------------------------------------------ the importer


def test_the_importer_refuses_a_locked_vault_before_a_run_row_exists(
    data_dir: Path, tmp_path: Path
) -> None:
    source = tmp_path / "delivery"
    make_pair(source, A)
    _lock()

    with pytest.raises(LockedError):
        Importer().run(source)

    assert _runs() == [], "nothing was started, so nothing reads as a failed delivery"
    _reopen()
    assert Importer().run(source).imported == 1, "the same folder imports once the vault opens"


def test_a_vault_locked_under_a_running_import_fails_the_run_honestly(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The one pair already in stays in; the run says why it stopped; the error goes up."""
    source = tmp_path / "delivery"
    make_pair(source, A)
    make_pair(source, B)
    seen = {"pairs": 0}
    original = Importer._process

    def lock_before_the_second(self, session, import_id, cand):
        seen["pairs"] += 1
        if seen["pairs"] == 2:
            _lock()
        return original(self, session, import_id, cand)

    monkeypatch.setattr(Importer, "_process", lock_before_the_second)

    with pytest.raises(LockedError):
        Importer().run(source)

    (run,) = _runs()
    assert run.finished_at is not None
    assert "locked" in (run.error or "").lower()
    with session_scope() as session:
        outcomes = [
            item.outcome
            for item in session.scalars(select(ImportItem).where(ImportItem.import_id == run.id))
        ]
    assert outcomes == [ImportItemOutcome.IMPORTED], "one in, and none filed as broken"
    _reopen()


# -------------------------------------------------------------------- the worker


def test_the_worker_waits_for_the_vault_and_then_imports(data_dir: Path, tmp_path: Path) -> None:
    source = tmp_path / "delivery"
    make_pair(source, A)
    with session_scope() as session:
        task_id = enqueue(
            session,
            "import_path",
            {"source_path": str(source), "verify_after": False, "check_proxies": False},
        ).id
    _lock()

    assert run_once() is True, "claimed, met the lock, and put back"

    with session_scope() as session:
        task = session.get(Task, task_id)
        assert task is not None
        assert task.state is TaskState.PENDING
        assert task.last_error == LOCKED
        assert task.attempts == 0, "a wait is not an attempt"
        task.next_run_at = utcnow()  # the minute has passed
    assert _runs() == [], "no run row reads as a failed delivery meanwhile"

    _reopen()
    assert run_once() is True

    with session_scope() as session:
        task = session.get(Task, task_id)
        assert task is not None and task.state is TaskState.DONE
    (run,) = _runs()
    assert run.imported == 1 and run.error is None


# --------------------------------------------------------------------- the route


def test_the_route_refuses_while_the_vault_is_locked(client, tmp_path: Path) -> None:
    source = tmp_path / "delivery"
    make_pair(source, A)
    assert (
        client.post(
            "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF
        ).status_code
        == 200
    )
    _lock()

    response = client.post("/api/v1/imports", json={"source_path": str(source)}, headers=CSRF)

    assert response.status_code == 409, response.text
    assert "locked" in response.text.lower()
    with session_scope() as session:
        assert session.scalars(select(Task).where(Task.kind == "import_path")).all() == []
    _reopen()
    queued = client.post("/api/v1/imports", json={"source_path": str(source)}, headers=CSRF)
    assert queued.status_code == 202, queued.text
