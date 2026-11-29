# ruff: noqa: F811 — see the import of `env` below
"""A run that finds its selling account in use waits for it; it does not fail.

Found by a third read of the audit's lines (2026-11-18, its K). The hourly price pass, the
buyers' books and a conversation rescan each hold the operator's connected account for as long
as a reply takes — up to forty-five seconds — and the balancer, which counts the accounts runs
are using, cannot see those holds. A run that started in such a moment opened its account
*after* its run row was written, inside the `try` whose `except Exception` files a run as
failed: `open_seller` waited thirty seconds and said *"… is being used by something else right
now. It will be tried again."* It was not tried again. The run row ended `failed`, the task
`done`, and the operator's confirmation was spent on a run that offered nothing.

The worker already knows this answer: a `SellerBusyError` gives the attempt back and puts the
task in the queue again (`worker._execute`). The run now opens its account before it writes
its row, and lets that one error reach the worker. The confirmation's fingerprint is on the
task, so it survives the wait.

No network: Telegram is the in-memory one, and the other holder is a thread.
"""

from __future__ import annotations

import contextlib
import threading

from sqlalchemy import select

# The rig, reused — imported as the top-level module pytest loads it as, never via `tests.…`
# (see `test_one_sale_per_number_per_buyer.py`). `env` is a fixture, so it lands under that
# name here and every test's `env` parameter "redefines" it (F811).
from test_the_buyers_own_sign_in_is_never_ended import (
    BUYER,
    PHONE,
    SELLER,
    _seed,
    env,  # noqa: F401
)

from app.server import worker
from app.server.domain.states import RunState, TaskState
from app.server.infra.db import utcnow
from app.server.infra.models import SellRun, Task
from app.server.services import run_queue, sellers
from app.server.services.settlement import account_set_hash


def _queue_the_run(env) -> int:
    """Queued as `POST /sell/runs` queues it: the confirmation spent at the click, the run
    handed the fingerprint of the confirmed set."""
    with env["sf"]() as session:
        task = run_queue.put_on_the_queue(
            session,
            buyer_key=BUYER["key"],
            phones=[PHONE],
            dry_run=False,
            limit=None,
            confirm_set_hash=account_set_hash([PHONE]),
            seller_phone=SELLER,
            retry_tried=False,
            sign_out_at_end=False,
        )
        session.commit()
        return task.id


@contextlib.contextmanager
def _something_else_holds_the_account(phone: str):
    """A price pass on the selling account, from another thread, for as long as the block."""
    lock = sellers._seller_lock(phone)
    taken, done = threading.Event(), threading.Event()

    def hold() -> None:
        with lock:
            taken.set()
            done.wait(10)

    thread = threading.Thread(target=hold, daemon=True)
    thread.start()
    assert taken.wait(5), "the stand-in never took the account"
    try:
        yield
    finally:
        done.set()
        thread.join(5)


def _sent_to_the_buyer(env) -> list[str]:
    return [text for peer_id, text in env["gw"].sent if peer_id == BUYER["peer_id"]]


def test_a_run_that_finds_its_account_in_use_goes_back_to_the_queue(env, monkeypatch) -> None:
    _seed(env, after_the_code=[])
    task_id = _queue_the_run(env)
    monkeypatch.setattr(sellers, "SELLER_LOCK_WAIT_S", 0.2)

    with _something_else_holds_the_account(SELLER):
        assert worker.run_once()

    with env["sf"]() as session:
        runs = [
            (run.id, run.state, (run.params or {}).get("error"))
            for run in session.scalars(select(SellRun))
        ]
        task = session.get(Task, task_id)
        # No run was begun, so none failed: nothing on the board says *failed* about a run that
        # never offered anything.
        assert runs == []
        assert task.state is TaskState.PENDING
        assert task.attempts == 0, "a wait is not an attempt"
        assert task.last_error == "the connected account was in use; waiting for it"
    assert _sent_to_the_buyer(env) == []


def test_the_confirmation_survives_the_wait(env, monkeypatch) -> None:
    """When the account is free again, the same task runs the run it was confirmed for."""
    _seed(env, after_the_code=[])
    task_id = _queue_the_run(env)
    monkeypatch.setattr(sellers, "SELLER_LOCK_WAIT_S", 0.2)
    with _something_else_holds_the_account(SELLER):
        worker.run_once()
    # The queue's own clock brings it back after `worker.BUSY_RETRY_AFTER`; here, now.
    with env["sf"]() as session:
        session.get(Task, task_id).next_run_at = utcnow()
        session.commit()

    assert worker.run_once()

    with env["sf"]() as session:
        task = session.get(Task, task_id)
        run = session.scalar(select(SellRun))
    assert task.state is TaskState.DONE
    assert run is not None and run.state is RunState.COMPLETED
    assert (task.result or {}).get("run_id") == run.id
    assert any(PHONE in text for text in _sent_to_the_buyer(env))


def test_an_account_that_will_not_open_still_fails_its_run_in_words(env, monkeypatch) -> None:
    """Only *in use* waits. Anything else that stops the account opening — it was signed out
    elsewhere, Telegram asked for a wait — is the run's to say, on its own row, as it always
    was: a wait would not change it."""
    _seed(env, after_the_code=[])
    task_id = _queue_the_run(env)

    async def refuse(phone, path):
        raise RuntimeError("the connected account's session is no longer authorised")

    monkeypatch.setattr(env["gw"], "seller_session", refuse)

    assert worker.run_once()

    with env["sf"]() as session:
        run = session.scalar(select(SellRun))
        task = session.get(Task, task_id)
    assert run is not None and run.state is RunState.FAILED
    assert "no longer authorised" in (run.params or {}).get("error", "")
    assert task.state is TaskState.DONE
    assert _sent_to_the_buyer(env) == []
