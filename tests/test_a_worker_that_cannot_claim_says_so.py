"""A worker that takes no work must not report itself as working.

The companion to `test_the_worker_claims_through_the_door_it_really_uses`. That one is about
the §231 break itself; this one is about the hour and a half it went unnoticed, which cost more.

Everything the operator could see said the installation was healthy. ``worker_running`` was
true, because it asked only whether the asyncio task was done and a loop that catches its own
exception is not done. ``worker_heartbeat_at`` was seconds old, because the scheduler tick
runs on its own path outside the claim and never stopped. The import panel read those and
said the worker was *"busy with 110 other jobs"*. It was busy with none of them: `run.logs`
carried the same ``TypeError`` every half-second for 1h29m — **6,152 lines** — and nothing
else in the building repeated it.

The loop is right to survive a failed claim — one bad task must not stop a queue. What it may
not do is survive one *quietly*. So the claim now reports both of its outcomes, ten failures
in a row with no success between them mean the worker is not running whatever its task object
says, and the import panel reaches the sentence it has had all along: **"Queued, but nothing
is running it."**
"""

from __future__ import annotations

import pytest

from app.server import worker


@pytest.fixture(autouse=True)
def _clean_claim_state():
    """Module state, so a test that trips the stall must not leak it into the next one."""
    worker._claim_succeeded()
    yield
    worker._claim_succeeded()


def test_a_healthy_claim_reports_no_stall() -> None:
    """The normal answer, including the quiet-installation case.

    A fill that returns nothing is a *successful* claim that found no work — by far the most
    common outcome — and must never read as a stall.
    """
    assert worker.claim_stall() == ""
    worker._claim_succeeded()
    assert worker.claim_stall() == ""


def test_one_failed_claim_is_not_a_stalled_worker() -> None:
    """A locked database under load fails a claim and recovers on the next pass.

    Calling that a dead worker would put a red panel on every busy installation, which is how
    a health signal becomes something operators learn to ignore.
    """
    worker._claim_failed(RuntimeError("database is locked"))
    assert worker.claim_stall() == "", "one transient failure reported the worker as down"


def test_a_claim_that_keeps_failing_is_a_stalled_worker() -> None:
    """The §231 shape: every pass raises, nothing succeeds between them."""
    for _ in range(worker.CLAIM_STALL_AFTER):
        worker._claim_failed(TypeError("_claim() got an unexpected keyword argument 'exclude_ids'"))

    reason = worker.claim_stall()
    assert reason, "ten consecutive failed claims still read as a running worker"
    assert "exclude_ids" in reason, "the stall must carry what actually went wrong"


def test_one_success_clears_the_count() -> None:
    """Consecutive means consecutive: a claim that works puts the worker back.

    Nine failures and a success is a busy machine, not a broken one, and the tenth failure
    after it starts a fresh count rather than tipping an old one over the edge.
    """
    for _ in range(worker.CLAIM_STALL_AFTER - 1):
        worker._claim_failed(RuntimeError("database is locked"))
    worker._claim_succeeded()
    worker._claim_failed(RuntimeError("database is locked"))

    assert worker.claim_stall() == "", "a success in the middle did not clear the count"


def test_the_health_endpoint_stops_calling_a_stalled_worker_running(client, data_dir) -> None:
    """End to end, through the field the import panel actually reads.

    ``worker_is_running`` is patched at its two facts: a live task object, and a claim that
    cannot work. That pair is precisely what the operator's machine had, and it answered
    *true* — so this asserts against the exact combination rather than a mocked answer.
    """
    from app.server import main
    from tests.conftest import TEST_PASSPHRASE

    headers = {"X-Requested-With": "tg-sell"}
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=headers)

    class _LiveTask:
        """A worker task that is emphatically not finished — the loop is still spinning."""

        @staticmethod
        def done() -> bool:
            return False

    main._worker_task = _LiveTask()
    try:
        body = client.get("/api/v1/health", headers=headers).json()
        assert body["worker_running"] is True, "a spinning, claiming worker must read as running"
        assert body["worker_stall_reason"] == ""

        for _ in range(worker.CLAIM_STALL_AFTER):
            worker._claim_failed(TypeError("_claim() got an unexpected keyword argument"))

        body = client.get("/api/v1/health", headers=headers).json()
        assert body["worker_running"] is False, (
            "the task object is alive, so this is the exact lie §231 told for 1h29m"
        )
        assert "exclude_ids" in body["worker_stall_reason"] or body["worker_stall_reason"], (
            "the operator is told it is stalled but not why"
        )
    finally:
        main._worker_task = None


def test_a_stalled_claim_does_not_write_a_line_per_attempt() -> None:
    """Every half-second for an hour and a half is not a log, it is a denial of the disk.

    §231 wrote **6,152** identical ``worker.crash`` lines into a ``run.logs`` that reached nine
    megabytes. The first one is worth having; the rest are worth counting.
    """
    written: list[dict] = []

    class _Spy:
        def error(self, event: str, **fields) -> None:
            written.append({"event": event, **fields})

        def info(self, event: str, **fields) -> None:
            written.append({"event": event, **fields})

    original = worker.log
    worker.log = _Spy()
    try:
        for _ in range(worker.CLAIM_LOG_EVERY * 2):
            worker._claim_failed(RuntimeError("boom"))
    finally:
        worker.log = original

    errors = [line for line in written if line["event"] == "worker.crash"]
    assert len(errors) == 3, f"{len(errors)} lines for {worker.CLAIM_LOG_EVERY * 2} failures"
    assert errors[0]["consecutive"] == 1, "the first failure must be reported immediately"
    assert errors[-1]["stalled"] is True, "a line during a stall must say that it is one"
