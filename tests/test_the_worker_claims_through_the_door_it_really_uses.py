"""The queue stopped completely for 1h29m, and the gate that would have caught it was owed.

Read off the operator's installation on 2026-09-15. Imports sat at *queued*, a sell run could
not be started, nothing verified — and `run.logs` had the reason every half-second, unchanged,
from 23:33:48Z to 01:02:31Z — **6,152 lines**::

    {"error": "_claim() got an unexpected keyword argument 'exclude_ids'",
     "stage": "claim", "event": "worker.crash", ...}

§231 added ``exclude_ids`` to :func:`claim_one` at the bottom and to :func:`_fill` at the top.
``_claim`` and ``_claim_in``, the two functions *between* them, were not touched — so every
claim the worker attempted raised ``TypeError`` before it reached the database. The loop's
``except Exception`` caught it, logged ``worker.crash``, and tried again after
``POLL_SECONDS``. For ever. The worker was not slow and was not stuck on a bad task: it never
took a single piece of work.

**The coverage was not missing.** That was the first guess and it is wrong, which is worth
recording so nobody adds tests against a hole that was never there: put the §231 signature
back and `test_two_workflows_run_at_the_same_time.py` turns **six red**, because those tests
drive `worker.loop` itself. The suite was a real gate. It simply had not been run — TODO-NOW
named it at the time, *"the full suite is the gate still owed"*, and §231 shipped anyway.

So what these add is not coverage but **legibility, and speed of it**. Those six drive the
whole async loop with fake handlers and fail on what they are really about — an import and a
run not being in flight together — several seconds in, describing a symptom. A direct call to
``_fill`` fails in a fraction of a second naming the fault itself, and the signature check
below is instant and reads as a sentence. When the queue is dead the difference between
*"lanes did not overlap"* and *"_claim cannot carry exclude_ids"* is most of the debugging.

They also pin the layer deliberately. ``_fill`` is the only door the running worker claims
through; every other test in the suite that claims at all claims through ``claim_one``, two
functions below it.
"""

from __future__ import annotations

from app.server.domain.states import TaskState
from app.server.infra.db import session_scope
from app.server.infra.models import Task
from app.server.worker import Claimed, _fill, _snapshot, enqueue


def test_the_fill_claims_work_when_the_machine_is_quiet(data_dir) -> None:
    """Nothing running: the exact call the loop makes on an idle installation.

    This is the call site that crashed first on every pass — ``in_flight.total == 0`` is true
    before anything has been claimed, so the exclusive claim ran, raised, and the fill never
    reached the lanes at all.
    """
    with session_scope() as session:
        enqueue(session, "verify_account", {"phone": "380000000001"})

    claimed = _fill("test-owner", _snapshot({}))

    assert claimed, "the fill claimed nothing from a queue with work due in it"
    assert claimed[0].kind == "verify_account"

    with session_scope() as session:
        task = session.get(Task, claimed[0].id)
        assert task is not None
        assert task.state is TaskState.LEASED, "claimed but never leased"
        assert task.lease_owner == "test-owner"


def test_the_fill_claims_work_while_something_else_is_running(data_dir) -> None:
    """Something in flight: the per-lane call site, which carries the same argument.

    Reached only when ``in_flight.total`` is non-zero, so the quiet-machine test above cannot
    stand in for it — on the operator's machine both were broken and only the first was ever
    reached.
    """
    with session_scope() as session:
        enqueue(session, "verify_account", {"phone": "380000000002"})

    in_flight = _snapshot(
        {
            "a-future": Claimed(
                id=999_001,
                kind="sell_run",
                payload={},
                attempts=1,
                max_attempts=3,
                lane="sell",
                account_id=None,
                proxy_id=None,
            )
        }
    )
    assert in_flight.total == 1, "the fixture must reach the per-lane branch, not the quiet one"

    claimed = _fill("test-owner", in_flight)

    assert claimed, "the fill claimed nothing while another lane was busy"
    assert claimed[0].kind == "verify_account"


def test_the_fill_does_not_hand_back_a_task_this_process_is_running(data_dir) -> None:
    """§231's actual subject, asserted where the worker would feel it.

    The exclusion is the reason ``exclude_ids`` exists; the test that covered it called
    ``claim_one`` directly, which is how the argument came to be threaded nowhere. A slow task
    whose lease has run out — nine minutes of clearing against a five-minute lease — must not
    come back out of the fill that is already running it.
    """
    with session_scope() as session:
        slow = enqueue(session, "scrub_account", {"phone": "380000000003"})
        slow_id = slow.id

    first = _fill("test-owner", _snapshot({}))
    assert first and first[0].id == slow_id

    # Its lease expires while the work is still going.
    with session_scope() as session:
        task = session.get(Task, slow_id)
        assert task is not None
        task.lease_until = task.lease_until.replace(year=2000)

    running = {"its-future": first[0]}
    again = _fill("test-owner", _snapshot(running))

    assert all(claim.id != slow_id for claim in again), (
        "the fill handed back the task it was already running"
    )

    with session_scope() as session:
        task = session.get(Task, slow_id)
        assert task is not None
        assert task.attempts == 1, "a second claim spent an attempt the work had not failed"


def test_every_layer_between_the_loop_and_the_queue_takes_the_same_arguments(data_dir) -> None:
    """The cheap check that would have caught it on its own.

    ``_fill`` calls ``_claim`` calls ``_claim_in`` calls ``claim_one``, and each one passes the
    filters along by name. When a filter is added at the bottom and used at the top, every
    signature in between has to carry it — the failure is a ``TypeError`` at runtime and
    nothing earlier, because Python does not check a keyword argument until the call happens.
    """
    import inspect

    from app.server.worker import _claim, _claim_in, claim_one

    for func in (claim_one, _claim, _claim_in):
        names = set(inspect.signature(func).parameters)
        assert "exclude_ids" in names, f"{func.__name__} cannot carry exclude_ids"
        assert "exclude_proxies" in names, f"{func.__name__} cannot carry exclude_proxies"
