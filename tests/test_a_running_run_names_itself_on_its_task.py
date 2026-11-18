# ruff: noqa: F811 — see the import of `env` below
"""A run says which run it is on its task, as soon as the run exists.

`POST /sell/runs` answers with a *task*; the worker makes the run row when it claims that task.
So the Sell dialog had to find the run some other way, and it compared clocks: the newest run
for this buyer whose `started_at`, stamped by the server, was no earlier than five seconds
before the browser's own click. On a hosted copy the two clocks are two machines; and a hand
sale to the same buyer inside that window matched as well. Found by the audit of how a sale
run is shown to the operator (2026-11-18, its F7).

`run_offers` now writes `{"run_id": …}` onto the task it is running under in the same
transaction that makes the run row, so `GET /tasks/{id}` names the run from the moment there is
one — while the run is still talking to the buyer — and the dialog follows the task alone.

No network: Telegram is the in-memory one, and the task is run by the worker as it runs any.
"""

from __future__ import annotations

import re
from datetime import timedelta
from pathlib import Path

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
from app.server.api.routes.imports import get_task
from app.server.domain.states import TaskState
from app.server.infra.models import SellRun, Task
from app.server.services import run_queue, settlement, verification
from app.server.services.settlement import account_set_hash

ROOT = Path(__file__).resolve().parents[1]


def _queue_the_run(env) -> int:
    """Queued exactly as `POST /sell/runs` queues it: the confirmation spent at the click, and
    the run handed the fingerprint of the confirmed set."""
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


def test_a_running_run_names_itself_on_its_task(env, monkeypatch) -> None:
    _seed(env, after_the_code=[])
    task_id = _queue_the_run(env)
    seen: dict = {}
    real = verification.open_account

    async def open_account(credential, **kwargs):
        # Mid-run: the account's own connection is being opened, nothing has finished.
        with env["sf"]() as session:
            answer = get_task(task_id, session=session, _="operator")
            seen["state"] = answer.state
            seen["result"] = dict(answer.result or {})
            seen["run_id"] = session.scalar(select(SellRun.id))
        return await real(credential, **kwargs)

    monkeypatch.setattr(verification, "open_account", open_account)

    assert worker.run_once()

    assert seen, "the run never opened the account's connection; the rig did not run"
    assert seen["state"] == TaskState.LEASED.value
    assert seen["run_id"] is not None
    assert seen["result"].get("run_id") == seen["run_id"], seen["result"]


def test_the_finished_task_still_names_its_run(env) -> None:
    """The worker's own answer at the end replaces the row's result; it names the run too."""
    _seed(env, after_the_code=[])
    task_id = _queue_the_run(env)

    assert worker.run_once()

    with env["sf"]() as session:
        task = session.get(Task, task_id)
        run_id = session.scalar(select(SellRun.id))
    assert task.state is TaskState.DONE
    assert (task.result or {}).get("run_id") == run_id


def test_the_dialog_asks_again_inside_a_confirmations_life() -> None:
    """The other clock the dialog compared: it re-previewed at the server's expiry less the
    browser's `Date.now()`. It now re-previews four minutes after an answer, on its own clock,
    and that has to stay inside the five minutes a confirmation lives — or a dialog left open
    presses *Start* into an expired one. The two numbers live in two languages; this ties them."""
    source = (ROOT / "app/web/src/features/inventory/sellQueue.ts").read_text(encoding="utf-8")
    match = re.search(r"TOKEN_REFRESH_MS = (\d+) \* 60_000", source)
    assert match is not None, "sellQueue.ts no longer says when the dialog asks again"

    refresh = timedelta(minutes=int(match.group(1)))
    assert refresh + timedelta(seconds=20) <= settlement.CONFIRM_TTL
