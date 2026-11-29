"""A run still waiting in the queue can be withdrawn, and only while it waits.

When every connected account is mid-run the balancer holds a new `sell_run` back (it starts
when one is free, which is what *whichever is free* promises). Nothing could take it back:
`POST /tasks/{id}/cancel` took an import or a chat scan and nothing else, so a run the operator
no longer wanted would start by itself, perhaps an hour later, and offer the numbers. Found by
the audit of how a sale run is shown to the operator (2026-11-18, its F6).

**Only while it waits.** A run the worker has taken may already have opened its run row and
be talking to a buyer; withdrawing its task then would stop nothing and say it had. That run
is stopped from its console, which finishes the account it is on (`POST /sell/runs/{id}/stop`).
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.server.domain.states import TaskState
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Task
from app.server.main import create_app
from app.server.services import run_queue

LOCAL = {"host": "127.0.0.1:8765"}
PHONES = ["526862462272", "526862462299"]


@pytest.fixture
def client():
    from app.server.schema import ensure_schema

    ensure_schema()
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def _key(*scopes: str) -> dict[str, str]:
    from app.server.services import api_keys

    with session_scope() as session:
        token = api_keys.mint(session, name="-".join(scopes) or "reader", scopes=list(scopes)).token
    return {**LOCAL, "x-api-key": token}


def _queued_run() -> int:
    """Queued exactly as `POST /sell/runs` queues one; nothing has claimed it."""
    with session_scope() as session:
        return run_queue.put_on_the_queue(
            session,
            buyer_key="tg_get",
            phones=PHONES,
            dry_run=False,
            limit=None,
            confirm_set_hash="0" * 64,
            seller_phone=None,
            retry_tried=False,
            sign_out_at_end=False,
        ).id


def _taken_by_the_worker(task_id: int) -> None:
    with session_scope() as session:
        task = session.get(Task, task_id)
        task.state = TaskState.LEASED
        task.lease_owner = "worker:1"
        task.lease_until = utcnow() + timedelta(minutes=5)
        task.started_at = utcnow()


def _state(task_id: int) -> TaskState:
    with session_scope() as session:
        return session.get(Task, task_id).state


def test_a_run_still_waiting_can_be_withdrawn(client) -> None:
    task_id = _queued_run()

    answer = client.post(f"/api/v1/tasks/{task_id}/cancel", headers=_key("inventory.write"))

    assert answer.status_code == 200, answer.text
    assert answer.json()["state"] == "dead"
    # Withdrawn on purpose: seen, so it never rings the bell as work that gave up.
    assert answer.json()["acknowledged_at"] is not None
    # And the numbers are free for a run the operator does want.
    with session_scope() as session:
        run_queue.nothing_queued_may_overlap(session, PHONES)


def test_a_run_the_worker_has_taken_is_not_withdrawn(client) -> None:
    task_id = _queued_run()
    _taken_by_the_worker(task_id)

    answer = client.post(f"/api/v1/tasks/{task_id}/cancel", headers=_key("inventory.write"))

    assert answer.status_code == 409
    # Where it is stopped instead: its console.
    assert "started" in answer.json()["detail"], answer.json()["detail"]
    assert _state(task_id) is TaskState.LEASED


def test_whoever_may_start_a_run_may_withdraw_it(client) -> None:
    """`sell.run` starts a run; a person holding only that must be able to take it back,
    the rule an import already follows (`test_an_importer_may_stop_and_requeue_an_import`)."""
    task_id = _queued_run()

    answer = client.post(f"/api/v1/tasks/{task_id}/cancel", headers=_key("sell.run"))

    assert answer.status_code == 200, answer.text
    assert _state(task_id) is TaskState.DEAD


def test_an_importer_may_not_withdraw_a_run(client) -> None:
    task_id = _queued_run()

    answer = client.post(f"/api/v1/tasks/{task_id}/cancel", headers=_key("imports.run"))

    assert answer.status_code == 403
    assert _state(task_id) is TaskState.PENDING


def test_a_withdrawn_run_is_never_queued_again_from_here(client) -> None:
    """A run is never retried by the worker: a second run over the same numbers is a re-offer
    nobody asked for. Withdrawing one does not make it retryable."""
    task_id = _queued_run()
    client.post(f"/api/v1/tasks/{task_id}/cancel", headers=_key("inventory.write"))

    answer = client.post(f"/api/v1/tasks/{task_id}/retry", headers=_key("inventory.write"))

    assert answer.status_code == 409
    assert _state(task_id) is TaskState.DEAD
