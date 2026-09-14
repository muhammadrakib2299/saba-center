"""Three faults found in the operator's own queue on 2026-09-15, within four minutes.

All three are the same shape — **the queue not being straight about work it already has** —
and all three were read off a running installation rather than imagined.

1. **The money path queued behind bulk clears.** `+584248712668` was the only live account on
   the machine. TG GET had refused it that evening for a cloud password, §222 queued the reset
   automatically, and it then sat `pending` for fifty minutes while four `scrub_account` tasks
   went through ahead of it. `scrub_account` is in `INTERACTIVE_KINDS` and
   `reset_cloud_password` was not — so the work that turns the last sellable number back into
   stock sorted *below* a housekeeping sweep. Exactly the fault
   `test_a_run_does_not_queue_behind_an_import` was written about, one kind along.

2. **A long task was re-claimed while it was still running.** `LEASE_SECONDS = 300`; a clear
   that emptied 950 chats ran about nine minutes. `_claim` skips a `LEASED` row only while
   `lease_until > now`, and nothing renews a *task's* lease as it works — so the worker took
   its own in-flight task a second time. Task `#3996` was observed at `attempts 4/3`: **past
   its own ceiling**, which is the tell.

3. **The drawer's button queued a second reset.** The operator pressed it again when nothing
   looked like it was happening, and got two open `reset_cloud_password` tasks on one account.
   `queue_reset` — the sweep's door — has checked for an open task since §222. `request_reset`,
   the button beside it, did not.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.server.domain.errors import ConflictError
from app.server.domain.states import Availability, TaskState
from app.server.infra.db import session_scope
from app.server.infra.models import Task
from app.server.services import cloud_password, inventory
from app.server.worker import INTERACTIVE_KINDS, claim_one, enqueue
from tests.conftest import SELL_PHONE

# ------------------------------------------------------- 1 · the money path goes first


def test_a_cloud_password_reset_is_claimed_before_a_clearing_sweep(data_dir) -> None:
    """The operator's exact queue, in the order it was actually in."""
    with session_scope() as session:
        for index in range(8):
            enqueue(session, "scrub_account", {"phone": f"5841400000{index:02d}"})
        # Queued last, and the only one of the nine that puts a number back on sale.
        reset = enqueue(session, "reset_cloud_password", {"phone": SELL_PHONE})
        reset_id = reset.id

    with session_scope() as session:
        claimed = claim_one(session, owner="test")
        assert claimed is not None
        assert claimed.id == reset_id, (
            f"the reset queued behind the clears again: claimed {claimed.kind} instead"
        )


def test_a_login_code_still_outranks_the_reset(data_dir) -> None:
    """The half of the ranking that is a refusal.

    The reset goes ahead of housekeeping because it is the only work in the lane that ends a
    stock-out. It must **not** go ahead of a buyer mid-sentence: a login code expires, and a
    number that is one minute from being sold outranks a number that is seven days from it.
    """
    with session_scope() as session:
        enqueue(session, "reset_cloud_password", {"phone": SELL_PHONE})
        code = enqueue(session, "read_login_code", {"phone": "584140000001"})
        code_id = code.id

    with session_scope() as session:
        claimed = claim_one(session, owner="test")
        assert claimed is not None
        assert claimed.id == code_id, f"claimed {claimed.kind} ahead of the login code"


def test_the_kinds_already_watched_keep_their_place(data_dir) -> None:
    """Adding one must not demote the five that were already there."""
    assert set(INTERACTIVE_KINDS) >= {
        "read_login_code",
        "settle_offer",
        "sell_run",
        "end_other_sessions",
        "scrub_account",
        "reset_cloud_password",
    }


# ------------------------------------------- 2 · a task in flight is not claimed twice


def test_a_task_this_process_is_running_is_not_claimed_again(data_dir) -> None:
    """The lease is for a worker that *died*, not for one that is merely slow.

    A second claim of a live task is never right: it spends an attempt the work has not
    failed, it costs a slot in a lane that is two wide, and past `max_attempts` it would file
    a running task as dead. One process is guaranteed here — `cli.py`'s PID lock refuses a
    second — so the process's own in-flight set is the whole of the answer, and the lease
    stays what it was designed to be: crash recovery.
    """
    with session_scope() as session:
        slow = enqueue(session, "scrub_account", {"phone": SELL_PHONE})
        slow_id = slow.id
        queued = enqueue(session, "scrub_account", {"phone": "584140000099"})
        queued_id = queued.id

    with session_scope() as session:
        first = claim_one(session, owner="test")
        assert first is not None and first.id == slow_id

    # Its lease runs out while the work is still going — nine minutes against a five-minute
    # lease is what a 950-chat clear actually did.
    with session_scope() as session:
        task = session.get(Task, slow_id)
        assert task is not None
        task.lease_until = task.lease_until.replace(year=2000)

    with session_scope() as session:
        again = claim_one(session, owner="test", exclude_ids={slow_id})
        assert again is not None, "the queue behind it must still move"
        assert again.id == queued_id, "it took the task it was already running"

    with session_scope() as session:
        task = session.get(Task, slow_id)
        assert task is not None
        assert task.attempts == 1, "a second claim would have spent an attempt it had not used"


def test_an_expired_lease_is_still_reclaimed_when_nobody_holds_it(data_dir) -> None:
    """The other half, and the reason this is an exclusion rather than a rule about leases.

    A task whose worker really is gone — the process died mid-clear — must come back. That is
    what the lease is for, and narrowing it to "never re-claim a leased row" would strand
    every task a crash left behind.
    """
    with session_scope() as session:
        orphan = enqueue(session, "scrub_account", {"phone": SELL_PHONE})
        orphan_id = orphan.id

    with session_scope() as session:
        claim_one(session, owner="dead-process")

    with session_scope() as session:
        task = session.get(Task, orphan_id)
        assert task is not None
        task.lease_until = task.lease_until.replace(year=2000)

    with session_scope() as session:
        # Nothing in flight here: this process is not running it.
        recovered = claim_one(session, owner="test", exclude_ids=frozenset())
        assert recovered is not None and recovered.id == orphan_id


# ------------------------------------------------ 3 · one open reset, however many clicks


def test_asking_twice_for_a_reset_queues_one_task(selling_world) -> None:
    """The button the operator pressed twice, because nothing said the first had landed."""
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        account.twofa_present = True
        account.twofa_password_enc = None
        account.availability = Availability.LOCKED_2FA

    with session_scope() as session:
        first = cloud_password.request_reset(session, SELL_PHONE, actor="operator")
        first_id = first.id

    with session_scope() as session:
        second = cloud_password.request_reset(session, SELL_PHONE, actor="operator")
        assert second.id == first_id, "a second press handed back the task already queued"

    with session_scope() as session:
        open_tasks = session.scalars(
            select(Task).where(
                Task.kind == "reset_cloud_password",
                Task.state.in_([TaskState.PENDING, TaskState.LEASED]),
            )
        ).all()
    assert len(open_tasks) == 1, f"{len(open_tasks)} open resets on one account"


def test_a_reset_can_be_asked_for_again_once_the_first_has_finished(selling_world) -> None:
    """Deduplication is about *open* work, not about the account for ever.

    The same distinction `scrubbing.queue` documents: only work that has not run yet blocks
    new work, so a reset that failed and was cleared away can be asked for a second time.
    """
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        account.twofa_present = True
        account.twofa_password_enc = None
        account.availability = Availability.LOCKED_2FA

    with session_scope() as session:
        first = cloud_password.request_reset(session, SELL_PHONE, actor="operator")
        first_id = first.id

    with session_scope() as session:
        task = session.get(Task, first_id)
        assert task is not None
        task.state = TaskState.DONE

    with session_scope() as session:
        again = cloud_password.request_reset(session, SELL_PHONE, actor="operator")
        assert again.id != first_id, "a finished reset is no longer in the way"


def test_a_number_with_no_password_is_still_refused(selling_world) -> None:
    """The guard that was already there keeps working, ahead of the new one."""
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        account.twofa_present = False

    with session_scope() as session, pytest.raises(ConflictError):
        cloud_password.request_reset(session, SELL_PHONE, actor="operator")
