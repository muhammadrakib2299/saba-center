"""When a task ran, whether a job's last run worked, and a health word that can be false.

Found by the 2026-11-11 review (`docs/REVIEW-2026-11-11.md`, **W6** — *things nobody can
see today*). Three of them:

* **A task had no start and no finish.** A row carries when it was queued and when it was
  last touched, and a heartbeat touches it every few seconds — so *how long did the import
  take* and *how long did that verify wait* had no answer anywhere.
* **A job that fails every time looked fresh.** The Jobs panel's clock is the moment the job
  was *queued*. A job whose task goes dead every period read *2 minutes ago*, in green.
* **`/health` said `"ok"` whatever was true** — a constant, beside a worker that had stopped
  claiming and a disk with nothing left on it.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.server import jobs, worker
from app.server.api.schemas import TaskOut
from app.server.domain.states import TaskState
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Task
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import work_report

#: A kind with a lane and nothing else to it; its handler is replaced in each test.
KIND = "purge_sessions"
#: A scheduled job, for the panel.
JOB = "consistency_sweep"


@pytest.fixture
def queue(monkeypatch):
    ensure_schema()

    def handler(payload: dict) -> dict:
        if payload.get("fail"):
            raise RuntimeError("it did not work")
        return {"ok": True}

    monkeypatch.setitem(worker._handlers, KIND, handler)
    monkeypatch.setitem(worker._handlers, JOB, handler)


def _queue(kind: str = KIND, **payload) -> int:
    with session_scope() as session:
        return worker.enqueue(session, kind, payload).id


def _task(task_id: int) -> Task:
    with session_scope() as session:
        task = session.get(Task, task_id)
        session.expunge(task)
        return task


# ------------------------------------------------------------------ a task's own times


def test_a_task_that_has_not_run_has_neither(queue) -> None:
    task = _task(_queue())

    assert task.started_at is None and task.finished_at is None


def test_a_task_says_when_it_started_and_when_it_ended(queue) -> None:
    # The database keeps a time to the millisecond. Taken to the microsecond, `before` could land
    # later in the same millisecond than the start it is compared with, and fail now and then.
    now = utcnow()
    before = now.replace(microsecond=now.microsecond - now.microsecond % 1000)
    task_id = _queue()

    assert worker.run_once("w1") is True

    task = _task(task_id)
    assert task.state is TaskState.DONE
    assert before <= task.started_at <= task.finished_at <= utcnow()


def test_a_failed_try_has_an_end_too(queue) -> None:
    """It goes back to the queue for its next try, and the try that failed still took time."""
    task_id = _queue(fail=True)

    worker.run_once("w1")

    task = _task(task_id)
    assert task.state is TaskState.PENDING and task.last_error
    assert task.started_at is not None and task.finished_at is not None


def test_the_next_try_starts_again_and_has_not_ended(queue) -> None:
    task_id = _queue(fail=True)
    worker.run_once("w1")
    first = _task(task_id)
    with session_scope() as session:
        session.get(Task, task_id).next_run_at = utcnow()  # not the back-off: now

    with session_scope() as session:
        assert worker.claim_one(session, "w1").id == task_id

    second = _task(task_id)
    assert second.started_at >= first.finished_at
    assert second.finished_at is None, "it is running, and still shows the last try's end"


def test_a_try_lost_with_the_app_has_no_end(queue) -> None:
    """Nobody knows when it stopped. A time written at the next start would say it ran all
    night."""
    task_id = _queue()
    with session_scope() as session:
        worker.claim_one(session, "the process that died")

    worker.recover_stale_leases()

    task = _task(task_id)
    assert task.started_at is not None
    assert task.finished_at is None


def test_the_api_carries_both(queue) -> None:
    task_id = _queue()
    worker.run_once("w1")

    out = TaskOut.model_validate(_task(task_id))

    assert out.started_at is not None and out.finished_at is not None


def test_how_long_each_kind_took_is_one_question(queue) -> None:
    """`GET /state` → `work.timing`: per kind over the last day, how many ran, how long they
    took, and the longest any waited to start."""
    for _ in range(2):
        _queue()
        worker.run_once("w1")
    with session_scope() as session:
        # One of them, made to have taken ninety seconds after waiting a minute.
        task = session.scalars(
            __import__("sqlalchemy").select(Task).where(Task.kind == KIND).limit(1)
        ).one()
        task.created_at = task.started_at - timedelta(seconds=60)
        task.finished_at = task.started_at + timedelta(seconds=90)

    with session_scope() as session:
        (row,) = [row for row in work_report.task_timing(session) if row["kind"] == KIND]

    assert row["runs"] == 2
    assert 89 <= row["longest_seconds"] <= 91
    assert 40 <= row["average_seconds"] <= 50
    assert 59 <= row["longest_wait_seconds"] <= 61


def test_an_old_run_is_not_in_todays_timing(queue) -> None:
    task_id = _queue()
    worker.run_once("w1")
    with session_scope() as session:
        task = session.get(Task, task_id)
        task.started_at = utcnow() - timedelta(days=3)
        task.finished_at = task.started_at + timedelta(seconds=5)

    with session_scope() as session:
        assert [row for row in work_report.task_timing(session) if row["kind"] == KIND] == []


# ------------------------------------------------------------------ a job's last run


def _job_row() -> dict:
    with session_scope() as session:
        (row,) = [row for row in jobs.status(session) if row["kind"] == JOB]
        return row


def _run_the_job(**payload) -> int:
    task_id = _queue(JOB, **payload)
    with session_scope() as session:
        jobs.mark_ran(session, JOB)
        session.get(Task, task_id).max_attempts = 1  # one try, so a failure is final
    worker.run_once("w1")
    return task_id


def test_a_job_that_worked_says_so(queue) -> None:
    _run_the_job()

    row = _job_row()
    assert row["last_outcome"] == "ok"
    assert row["last_ok_at"] is not None
    assert row["failing"] is False


def test_a_job_that_failed_does_not_look_fresh(queue) -> None:
    """Its clock was reset when it was queued; that is all the panel had."""
    _run_the_job(fail=True)

    row = _job_row()
    assert row["age_seconds"] is not None and row["age_seconds"] < 60, "the clock, as it was"
    assert row["last_outcome"] == "failed"
    assert row["failing"] is True
    assert "it did not work" in row["last_error"]
    assert row["last_ok_at"] is None


def test_it_remembers_the_last_time_it_did_work(queue) -> None:
    _run_the_job()
    worked_at = _job_row()["last_ok_at"]
    _run_the_job(fail=True)

    row = _job_row()
    assert row["failing"] is True
    assert row["last_ok_at"] == worked_at


def test_a_failure_somebody_has_looked_at_is_not_still_failing(queue) -> None:
    """Dismissed on Settings → Lanes, or withdrawn on purpose: seen, so not news."""
    task_id = _run_the_job(fail=True)
    with session_scope() as session:
        session.get(Task, task_id).acknowledged_at = utcnow()

    assert _job_row()["failing"] is False


def test_a_job_that_has_never_run_claims_nothing(queue) -> None:
    row = _job_row()

    assert (row["last_outcome"], row["last_ok_at"], row["failing"]) == (None, None, False)


# ------------------------------------------------------------------ /health


def test_nothing_wrong_is_ok() -> None:
    assert (
        work_report.health_problems(
            worker_expected=True,
            worker_running=True,
            stall_reason="",
            disk_free_bytes=50 * 1024**3,
            failing_jobs=[],
        )
        == []
    )


def test_a_worker_that_is_not_taking_work_is_a_problem() -> None:
    said = work_report.health_problems(
        worker_expected=True,
        worker_running=False,
        stall_reason="database is locked",
        disk_free_bytes=50 * 1024**3,
        failing_jobs=[],
    )

    assert len(said) == 1 and "database is locked" in said[0]


def test_a_worker_that_was_never_asked_for_is_not() -> None:
    """The suite, and nothing else, runs the server without one."""
    assert (
        work_report.health_problems(
            worker_expected=False,
            worker_running=False,
            stall_reason="",
            disk_free_bytes=50 * 1024**3,
            failing_jobs=[],
        )
        == []
    )


def test_a_disk_with_nothing_left_is_a_problem() -> None:
    said = work_report.health_problems(
        worker_expected=True,
        worker_running=True,
        stall_reason="",
        disk_free_bytes=100 * 1024**2,
        failing_jobs=[],
    )

    assert len(said) == 1 and "disk" in said[0]


def test_a_disk_nobody_could_measure_is_not() -> None:
    """Zero is what the diagnostic writes when it could not read the figure."""
    assert (
        work_report.health_problems(
            worker_expected=True,
            worker_running=True,
            stall_reason="",
            disk_free_bytes=0,
            failing_jobs=[],
        )
        == []
    )


def test_a_job_that_failed_its_last_run_is_a_problem() -> None:
    said = work_report.health_problems(
        worker_expected=True,
        worker_running=True,
        stall_reason="",
        disk_free_bytes=50 * 1024**3,
        failing_jobs=["backup", "sync_prices_all"],
    )

    assert len(said) == 1 and "backup" in said[0] and "sync_prices_all" in said[0]


def test_health_answers_200_and_says_which(queue, monkeypatch) -> None:
    """The launchers and the desktop app read the HTTP answer to know the server is up, so
    that stays 200. The word in the body is what can now be `degraded`."""
    client = TestClient(create_app(), base_url="http://127.0.0.1:8765")
    headers = {"x-requested-with": "tg-sell"}
    # No lifespan here, so no worker loop — and a real one would race this test for its task.
    monkeypatch.setattr("app.server.main.worker_is_running", lambda: True)

    healthy = client.get("/api/v1/health", headers=headers)
    assert healthy.status_code == 200
    assert (healthy.json()["status"], healthy.json()["problems"]) == ("ok", [])

    _run_the_job(fail=True)
    unwell = client.get("/api/v1/health", headers=headers)

    assert unwell.status_code == 200
    assert unwell.json()["status"] == "degraded"
    assert JOB in unwell.json()["problems"][0]


def test_health_says_when_the_worker_is_not_there(queue) -> None:
    """The server answering with no worker behind it: every queue on every screen is dead."""
    client = TestClient(create_app(), base_url="http://127.0.0.1:8765")

    answer = client.get("/api/v1/health", headers={"x-requested-with": "tg-sell"})

    assert answer.status_code == 200
    assert answer.json()["status"] == "degraded"
    assert "worker" in answer.json()["problems"][0]
