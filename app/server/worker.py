"""The durable worker: a leased task table and one asyncio consumer, running in lanes.

Leases rather than locks — a crashed process's work expires and is reclaimed, which is
how a run survives a restart (I9).

Nothing that talks to Telegram or a buyer ever runs inside an HTTP request.

**The loop runs lanes, not a batch** (**D74**). It used to claim a batch, ``gather`` it, and
claim nothing more until every task in it had finished, which meant an import and a selling
run could not overlap in either order: the import was a serial kind so it held the loop alone,
and the run held the batch window open for the length of a buyer conversation. Now every kind
belongs to a lane (:mod:`app.server.lanes`), each lane has its own width, and the loop refills
a slot the moment its own task ends — ``asyncio.wait(..., FIRST_COMPLETED)`` rather than
``gather``. A full lane drops out of the claim, so no lane's backlog can hide another lane's
work behind it.

Claiming is still strictly serial and still exactly as it was: one short database write, with
``claim_one``'s per-account guard (**B23**) and its lease semantics untouched. Only the
*running* is parallel, because that is the part that is a minute of network.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import inspect
import os
import socket
import threading
import time
from collections.abc import Callable, Collection, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, NamedTuple

from sqlalchemy import (
    and_,
    bindparam,
    delete,
    exists,
    func,
    insert,
    or_,
    select,
    union_all,
    update,
)
from sqlalchemy.orm import Session

from .config import get_settings
from .domain.errors import BuyersNumberError, LockedError, NoExitError
from .domain.states import TaskState
from .infra.db import in_parts, session_scope, utcnow
from .infra.logging import get_logger
from .infra.models import Account, Task
from .infra.telegram.gateway import FloodWait
from .lanes import EXCLUSIVE_KINDS, LANES, configured_width, lane_of
from .services.importing import Importer, validate_source
from .services.sellers import SellerBusyError

log = get_logger("worker")

LEASE_SECONDS = 300
#: How often a running task renews its leases. A lease is a *claim*, not a budget: the task
#: lease was a fixed five minutes set once at claim, the account lease a fixed two for a scrub —
#: and a scrub of 950 chats takes nine. Past the expiry the account left `busy_accounts`, and a
#: verify, a login-code read or a run's pre-flight for that number could be claimed and dial the
#: same session file mid-clear (2026-11-01 review, §5.4). Renewed for as long as the handler
#: runs, a lease now expires only when the process holding it is gone.
HEARTBEAT_SECONDS = 60.0
POLL_SECONDS = 0.5
#: How many idle poll cycles between scheduler ticks. At POLL_SECONDS this is ~20s, tight enough
#: that the 60-second near-real-time channel job fires on time; when the worker is busy, ticks
#: accrue faster and the scheduler runs more often still. schedule_due is cheap and idempotent.
SCHEDULER_EVERY_TICKS = 40

#: How long to wait before re-trying work that needs an unlocked vault. Long enough that a
#: person has a chance to type a passphrase — the old exponential backoff gave them seven
#: seconds and then gave up permanently.
LOCKED_RETRY_AFTER = timedelta(seconds=60)

#: When to stop waiting. A vault locked for a day means nobody is coming.
LOCKED_GIVE_UP_AFTER = timedelta(days=1)

#: How long to wait before re-trying work that wanted a connected account somebody else was
#: holding. Longer than a flood wait's floor and much shorter than a run: the common holder
#: is a selling run, and the common waiter is a price pass whose own clock is a minute.
BUSY_RETRY_AFTER = timedelta(seconds=90)

#: When to stop waiting for it. A run holds its account for its whole length, which for a batch
#: of hundreds at a buyer's pace is hours; a day of waits is an account something never let go
#: of. The wait came back every ninety seconds for ever before (the setup review's S6), with
#: every task for that account held in the queue and nothing on the bell.
BUSY_GIVE_UP_AFTER = timedelta(days=1)

#: How often a first-sync step that waits for its scan looks again while the scan runs.
SCAN_LOOK_AGAIN = timedelta(seconds=15)

#: The mark a stop leaves in the data folder when **the app was asked to stop** (review W2).
#:
#: From the next start, a stop and a crash look the same: a task still leased by a process
#: that is gone. They are not the same. A task that takes the app down must not be handed out
#: again for ever, so a lease lost on the last attempt is a dead task
#: (:func:`recover_stale_leases`) — but closing the app while an import runs is not the import
#: failing, and three ordinary evenings would otherwise be three attempts. So whatever stops
#: the app on purpose says so here, and the next start gives the interrupted attempt back.
#:
#: A file rather than a row, because three things write it and two of them are not Python: the
#: worker's own loop, on a stop it was asked for; the desktop wrapper (`desktop/stop.cjs`),
#: before it asks its server to stop, since a server that does not stop in time is ended
#: outright, which on Windows is not a signal the server can hear; and the installer, once it
#: has closed an open copy (`desktop/build/installer.nsh`, D238). A crash, a power cut and a
#: forced close write nothing, which is the point.
STOP_ASKED_FILE = "worker.stop-asked"

#: Work that is tried **once**, and is therefore never handed out again by a start that finds
#: it on a lease — whether or not the stop was asked for (**D150**, 2026-11-18).
#:
#: The mark above gives an interrupted task its attempt back, which is right for an import and
#: wrong for a run. A ``sell_run`` is queued with ``max_attempts = 1`` (`run_queue`: *a run is
#: never retried*), so the attempt given back was its only one: the next start queued it again
#: with the payload it was queued with, and the run began by itself with nobody there. Closed
#: during its first number, before the number went out, the set it was confirmed for is still
#: the set, so even the fingerprint matched; a dry run carries none at all. Being closed is
#: still not an *attempt* — the run is filed as dead rather than as failed, on the bell, with
#: the sentence below — but nothing that sells starts without a person.
#:
#: Named, and also read off ``max_attempts``: a kind added later with one attempt is held back
#: by the same rule without being listed here.
TRIED_ONCE = frozenset({"sell_run"})

#: What a run the app stopped under says for itself, on the bell and on Settings → Lanes.
RUN_NOT_STARTED_AGAIN = (
    "The app closed during this run; it is not started again. Start it again from Inventory "
    "if you still want it."
)

#: How long a stop waits for work already in flight before giving up on it. A lease outlives
#: the process, so an abandoned task is reclaimed rather than lost — but a run three seconds
#: from writing a sale should be allowed to write it.
#:
#: **Under** the ten seconds ``main.lifespan`` gives the whole worker task, deliberately. Set
#: above it, this number would never be reached: the lifespan's ``wait_for`` would cancel the
#: loop first and the grace would be a comment describing something that does not happen.
SHUTDOWN_GRACE_SECONDS = 8.0

#: Kinds that may run **beside each other** — now derived from the lanes rather than listed,
#: because "may this share a worker" and "how wide is this kind of work" had become two
#: spellings of one fact and they were drifting apart.
#:
#: A kind is parallel exactly when its lane is more than one wide and does not own the
#: machine. So `verify_account` and `sell_run` are, as they were; `import_path`,
#: `reconcile_all`, `backup` and `purge_sessions` are not, as they were. Read at import from
#: the lane's *declared* shape, not from the operator's current setting — this is the design
#: statement, and narrowing a lane to one for an evening should not rewrite it.
PARALLEL_KINDS = frozenset(
    kind for lane in LANES if not lane.exclusive and lane.width > 1 for kind in lane.kinds
)

#: Kinds that only **dial the account they name**, and that no buyer is waiting on. While
#: Telegram's own wait on that account is running (``accounts.flood_until``, review **T3**)
#: they are not claimed: the task stays due, spends no attempt, and is handed out once the
#: wait is over — the same quiet wait a leased account already gets, and for the same
#: reason. A dial inside the wait is answered with the wait again, or a longer one.
#:
#: Named, not derived, like the lanes: two account-scoped kinds are left out on purpose.
#: ``settle_offer`` **writes the sale** before it dials anything, and its sign-out is owed
#: to a buyer inside a window; ``read_login_code`` is read for a buyer who is waiting for
#: it. Neither is held back by a date on the row — if the wait is real they meet it and
#: are deferred past it, as they always were (`_execute`).
WAITS_OUT_A_FLOOD_WAIT = frozenset(
    {
        "verify_account",
        "reproxy_and_verify",
        "provider_exit_and_verify",
        "conversation_scan",
        "end_other_sessions",
        "scrub_account",
        "reset_cloud_password",
        "remove_cloud_password",
        "cancel_cloud_password_reset",
    }
)

#: The longest one task of each kind may run, in seconds, before the worker stops waiting for
#: it — or ``None`` for a kind that has no ceiling, with the reason beside it (review **T4**).
#:
#: A running task's leases are renewed for as long as its handler runs (`_LeaseHeartbeat`),
#: which is right for a clear that takes nine minutes and wrong for a call that never comes
#: back: an exit that stops carrying a connection after it opened held the task's slot — one
#: of the two a person is standing over — and the account, until the app was restarted. Every
#: call on a stock account's connection has its own deadline now, inside the adapter; this
#: is the backstop for whatever a deadline does not cover. A handler past its ceiling is
#: cancelled, its `finally` runs, and the task is filed as a failure like any other: tried
#: again, and dead — with its notice on the bell — after the last attempt.
#:
#: **Generous on purpose.** Each is several times what the work has ever been seen to take;
#: a ceiling that stops work that is going well is a worse fault than the one it guards.
#:
#: Async kinds only, and every one of them: a synchronous handler runs on a thread, and a
#: thread cannot be stopped. Named rather than defaulted, like the lanes, so a new kind
#: chooses — `tests/test_every_call_after_the_connect_has_a_time_limit.py` fails for one that
#: is missing.
CEILING_SECONDS: dict[str, float | None] = {
    # One stock account's own dial, through its own exit.
    "verify_account": 15 * 60,  # three bounded steps and one retry; under five minutes
    "reproxy_and_verify": 20 * 60,  # a probe of each fresh exit, then the verify
    "provider_exit_and_verify": 20 * 60,
    "conversation_scan": 30 * 60,  # up to 500 chats, read a page at a time
    "read_login_code": 20 * 60,  # the wait for the code may be asked to be ten minutes
    "settle_offer": 15 * 60,  # the sale, the archive copy, one sign-out
    "end_other_sessions": 10 * 60,
    "reset_cloud_password": 10 * 60,
    "remove_cloud_password": 10 * 60,
    "cancel_cloud_password_reset": 10 * 60,
    "scrub_account": 60 * 60,  # 950 chats ran nine minutes (2026-11-01)
    # A batch, not a task: up to 500 numbers at a buyer's pace. Each number's own calls are
    # bounded, and the run has its own stops (**D82**, the emergency stop).
    "sell_run": None,
    # Self-requeueing: one look at the buyer's chat and then the queue again.
    "watch_hand_sale": None,
    # Through the operator's own connected account, which dials with no exit in between and
    # has `cooldown_until` and `SellerBusyError` of its own. Every read on it has a deadline
    # since the setup review's S5 (`TelethonSellerSession`), so a pass that only reads cannot
    # be held by a call that never comes back: these need no ceiling of their own.
    "buyer_stats": None,
    "seller_health": None,
    "seller_sync": None,
    "seller_conversation_scan": None,
    # Its first read of a busy account pages up to 400 × 100 messages a chat (`buyer_history`):
    # no ceiling without a measured run to set it from. Each page has its deadline.
    "seller_history_sync": None,
    # D259: a call to center and, per Telegram account, a QR sign-in polled for twenty seconds;
    # a pass with a handful of accounts is a couple of minutes at most.
    "bring_connections": 10 * 60,
    "sync_price_channels": None,
    "sync_buyer_history": None,
    # These two send. A send and a button press have no deadline — what they leave at the
    # buyer's end is not known when one passes — so the pass is bounded as a whole: the first
    # sync's *Getting buyer prices* had a limit for each bot's answer and none for the step
    # (S5). Each is an hourly pass, and one still asking when the next is due has stopped
    # asking. Its own work is a few minutes: 45 s for a bot that does not answer, about 135 s
    # for one that answers with a menu first, a page's deadline for each read.
    "sync_prices_all": 60 * 60,
    "sync_buyer_books": 60 * 60,
}


class TaskRanTooLong(Exception):
    """A handler was stopped at its ceiling (:data:`CEILING_SECONDS`). Its message is what
    the task row says, so it is written for the person who reads the dead-task notice."""


#: Kinds whose next try is the hour's own pass. Stopped at the ceiling, one was queued again two
#: seconds later, and once more after that: every buyer asked three times over three hours.
_STOPPED_IS_FINAL = frozenset({"sync_prices_all", "sync_buyer_books"})


class NotYet(Exception):
    """A handler's work reads what another task makes, and that task has not made it yet.

    Neither a failure nor an attempt: `_execute` puts the task back until ``until``, with
    ``reason`` on its row, which is what the screens that show a waiting task say.
    """

    def __init__(self, reason: str, *, until: datetime) -> None:
        super().__init__(reason)
        self.reason = reason
        self.until = until


Handler = Callable[[dict[str, Any]], Any]
_handlers: dict[str, Handler] = {}

#: The task ``run_once`` is executing, for handlers that write live progress back to the
#: task row without changing every handler's signature.
_current_task_id: contextvars.ContextVar[int | None] = contextvars.ContextVar(
    "worker_current_task_id", default=None
)


def current_task_id() -> int | None:
    """The task this code is running under, or ``None`` outside the worker (a test, the CLI).

    An async handler's event loop is started from inside :func:`_execute`, so it carries the
    variable with it. ``run_offers`` reads it to name its run on its own task the moment the
    run exists (2026-11-18, the audit's F7)."""
    return _current_task_id.get()


def _call(
    func: Handler, payload: dict[str, Any], *, kind: str = "", ceiling: float | None = None
) -> dict[str, Any]:
    """Handlers may be sync or async.

    An async handler runs in its own event loop inside the worker thread, so Telegram work
    never blocks the API's loop and never needs one to already exist.

    ``ceiling`` stops an async handler that has run that many seconds (review T4,
    :data:`CEILING_SECONDS`): it is cancelled where it is waiting, its own ``finally`` puts
    the connection down and gives the account back, and :class:`TaskRanTooLong` is raised
    in its place. A ``TimeoutError`` the handler raised by itself is not that, and is passed
    on with its own words.
    """
    if not inspect.iscoroutinefunction(func):
        return func(payload) or {}
    if not ceiling:
        return asyncio.run(func(payload)) or {}

    async def bounded() -> Any:
        try:
            async with asyncio.timeout(ceiling) as scope:
                return await func(payload)
        except TimeoutError as exc:
            if not scope.expired():
                raise
            minutes = ceiling / 60
            raise TaskRanTooLong(
                f"stopped after {minutes:g} minute{'s' if minutes != 1 else ''} without "
                f"finishing — longer than {kind or 'this work'} is ever given. Whatever it "
                "was waiting for did not answer"
            ) from exc

    return asyncio.run(bounded()) or {}


def handler(kind: str) -> Callable[[Handler], Handler]:
    def register(func: Handler) -> Handler:
        _handlers[kind] = func
        return func

    return register


def worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


# --- enqueue ---------------------------------------------------------------
def enqueue(
    session: Session,
    kind: str,
    payload: dict[str, Any],
    *,
    idempotency_key: str | None = None,
    account_id: int | None = None,
) -> Task:
    if idempotency_key:
        existing = session.scalar(select(Task).where(Task.idempotency_key == idempotency_key))
        if existing is not None:
            if existing.state in (TaskState.PENDING, TaskState.LEASED):
                return existing
            # The key named work that is over. Returning the finished row made `settle_offer`
            # answer 202 with a *dead* task for the life of the database once a settlement had
            # died, and kept a hand-sale's `watch:<offer>` chain from ever restarting. A key
            # deduplicates what has not run yet; a terminal row steps aside, keeping a key of
            # its own so it is still findable by what it was.
            existing.idempotency_key = _retired_key(idempotency_key, existing.id)
            session.flush()
    task = Task(kind=kind, payload=payload, idempotency_key=idempotency_key, account_id=account_id)
    session.add(task)
    session.flush()
    return task


def _retired_key(key: str, task_id: int) -> str:
    """``key#id``, trimmed so the column's 120 characters are never exceeded."""
    suffix = f"#{task_id}"
    return key[: 120 - len(suffix)] + suffix


class Queued(NamedTuple):
    """One task for :func:`enqueue_many`: what :func:`enqueue` takes, less the kind."""

    payload: dict[str, Any]
    idempotency_key: str | None = None
    account_id: int | None = None


def enqueue_many(session: Session, kind: str, wanted: Sequence[Queued]) -> int:
    """Queue many tasks of one kind, each by the rule :func:`enqueue` keeps for one (D264).

    A key that names work still waiting or running queues nothing; a key that names work
    that is over steps aside (:func:`_retired_key`) and the task is queued; the same key
    twice in one call is queued once. Returns how many tasks were made.

    For the health scan of an import, which queues a proof of sign-in for every account it
    brought. One at a time that was two questions for each inside one transaction: 4 to 6
    seconds for 3,334 accounts, so a minute for a folder of 40,000 with the database's one
    write lock held, and every other write failing after its fifteen seconds of waiting.
    Here it is a question for each 900 keys and one statement that writes all the rows.
    """
    keys = list(dict.fromkeys(item.idempotency_key for item in wanted if item.idempotency_key))
    held: dict[str, tuple[int, TaskState]] = {}
    for part in in_parts(keys):
        for task_id, key, state in session.execute(
            select(Task.id, Task.idempotency_key, Task.state).where(Task.idempotency_key.in_(part))
        ):
            held[key] = (task_id, state)
    over = [
        {"task_id": task_id, "retired": _retired_key(key, task_id)}
        for key, (task_id, state) in held.items()
        if state not in (TaskState.PENDING, TaskState.LEASED)
    ]
    if over:
        # On the table itself: one statement run for each of them, with nothing built. A task
        # of these already built in this session keeps the key it was read with.
        tasks = Task.__table__
        session.execute(
            update(tasks)
            .where(tasks.c.id == bindparam("task_id"))
            .values(idempotency_key=bindparam("retired")),
            over,
        )
    waiting = {
        key for key, (_, state) in held.items() if state in (TaskState.PENDING, TaskState.LEASED)
    }
    rows = []
    for item in wanted:
        if item.idempotency_key:
            if item.idempotency_key in waiting:
                continue
            waiting.add(item.idempotency_key)  # a second one under this key adds nothing
        rows.append(
            {
                "kind": kind,
                "payload": item.payload,
                "idempotency_key": item.idempotency_key,
                "account_id": item.account_id,
            }
        )
    if rows:
        session.execute(insert(Task), rows)
    return len(rows)


# --- handlers --------------------------------------------------------------
def progress_payload(report: Any) -> dict[str, Any]:
    """The live-progress contract stored under ``Task.result["progress"]``.

    ``report`` is the importer's :class:`~app.server.services.importing.ImportReport`,
    which the worker's progress callback receives after the scan and after every pair.
    """
    from .domain.phones import mask

    total = int(report.total or 0)
    # The pair the importer has just finished with. The callback fires once per pair, so this
    # is the newest item there is — "last done" rather than "in progress", and worth saying
    # plainly: a bar that only moves tells the operator a folder is being read, and a number
    # tells them *which* one, which is what they need when a big delivery slows down.
    #
    # It is deliberately not called "health checking". The import loop copies files; proving
    # a sign-in happens afterwards, in its own tasks, and the report's Health scan is where
    # that progress lives. Saying otherwise here would describe work that is not running yet.
    items = getattr(report, "items", None) or []
    last = items[-1] if items else None
    return {
        "status": "cancelled" if getattr(report, "cancelled", False) else "running",
        # The run row this task is writing, so a page that watched a stopped copy can offer
        # to scan what was copied without a second lookup.
        "import_id": getattr(report, "import_id", None),
        "total": total,
        "processed": int(report.found),
        "imported": int(report.imported),
        "duplicate": int(report.duplicates_skipped),
        "quarantined": int(report.quarantined),
        "failed": int(report.failed),
        "percentage": round((report.found * 100) / total) if total else 100,
        "current": mask(last.phone) if last and last.phone else "",
        "current_outcome": last.outcome.value if last else "",
    }


#: How often live progress may touch the task row. The importer calls the callback once
#: per pair; a thousand-pair folder should not mean a thousand small UPDATEs.
PROGRESS_WRITE_INTERVAL_S = 0.8


def _write_progress(task_id: int, report: Any) -> None:
    """Best-effort live progress. A failure here must never fail the import itself."""
    with contextlib.suppress(Exception), session_scope() as session:
        task = session.get(Task, task_id)
        if task is not None:
            task.result = {"progress": progress_payload(report)}


def _spent_last_attempt(task_id: int) -> bool:
    """Will `_execute` mark this task dead if the handler raises now?

    The claim counts the attempt as it leases, so the row already carries this one.
    """
    with session_scope() as session:
        task = session.get(Task, task_id)
        return task is not None and task.attempts >= task.max_attempts


def _run_this_task_was_writing(task_id: int | None) -> int | None:
    """The import run an earlier attempt of this task opened, if there was one (review I3).

    The progress snapshot on the task row names it from the moment the folder has been
    scanned, before the first pair is copied — and a task row outlives the attempt that
    wrote it. So an import that runs twice (a power cut, a vault locked under it) can find
    its own run and carry on, instead of opening a second one in which everything the first
    attempt took is a duplicate.
    """
    if task_id is None:
        return None
    with session_scope() as session:
        task = session.get(Task, task_id)
        progress = (task.result or {}).get("progress") if task is not None else None
        found = progress.get("import_id") if isinstance(progress, dict) else None
    return int(found) if isinstance(found, int) and not isinstance(found, bool) else None


@handler("import_path")
def _import_path(payload: dict[str, Any]) -> dict[str, Any]:
    from .services import incoming_deliveries

    source = validate_source(str(payload["source_path"]))
    verify = bool(payload.get("verify_after", True))
    proxies = bool(payload.get("check_proxies", True))
    scan_conversations = bool(payload.get("scan_conversations", False))
    task_id = _current_task_id.get()
    last_write = 0.0

    def progress(report: Any) -> None:
        nonlocal last_write
        if task_id is None:
            return
        now = time.monotonic()
        final = (
            int(report.found) >= int(report.total or 0) and int(report.total or 0) > 0
        ) or bool(getattr(report, "cancelled", False))
        if not final and now - last_write < PROGRESS_WRITE_INTERVAL_S:
            return
        last_write = now
        _write_progress(task_id, report)

    try:
        report = Importer().run(
            Path(source),
            note=payload.get("note"),
            verify_after=verify,
            check_proxies=proxies,
            progress=progress,
            task_id=task_id,
            resume_import_id=_run_this_task_was_writing(task_id),
        )
    except LockedError:
        # A deferral, not a failure: the task waits for the vault and runs this folder again,
        # so what was staged for it has to still be there.
        raise
    except Exception:
        # The worker retries over the same tree; only once it has given up is the staged
        # plaintext without a future, and then it goes with the attempt.
        # The delivery itself is kept (review I4): it was not imported, and its card is where
        # the operator accepts it again once whatever failed has been put right.
        if task_id is not None and _spent_last_attempt(task_id):
            incoming_deliveries.tidy_staged_source(Path(source), finished=False)
        raise

    # A delivery accepted on the Imports page or a `.zip` the operator named was unpacked
    # into the app's own staging area, as plaintext sessions. The run is over — finished or
    # stopped — and every pair it took is in the vault, so the copy goes; the manifest stays
    # for the card. The operator's own folders are not the app's to tidy and are left alone.
    #
    # **Finished** is the word that matters (review I4). A run the operator stopped has taken
    # only some of the pairs: the plaintext tree still goes, and the archive it was unpacked
    # from stays, with the delivery back on its card to be accepted again for the rest.
    incoming_deliveries.tidy_staged_source(Path(source), finished=not report.cancelled)

    # Workflow A, step 8: copying the files is not the end of an import. Every new
    # account is asked whether it still signs in, and the exits are dialled once.
    #
    # **Not after a stop.** A run the operator stopped part-way keeps the pairs it took, but
    # they are not dialled behind the operator's back: *Stop importing* used to stop the copy
    # at the next pair and then start the scan anyway — hundreds of dials the page had no
    # button for (2026-11-09). What was copied sits `unverified`, and the page offers to scan
    # it (`POST /imports/{id}/rescan`) when the operator is ready.
    scan = {"verify_queued": 0, "proxy_check": 0}
    if (verify or proxies or scan_conversations) and report.imported and not report.cancelled:
        from .services.importing import schedule_scan

        with session_scope() as session:
            scan = schedule_scan(
                session,
                report.import_id,
                verify=verify,
                proxies=proxies,
                scan_conversations=scan_conversations,
            )

    # H-36 (D235): what this import added goes to the hub as well, as this computer's. Only
    # written down here; the hub turn sends it, and tries again while the hub is out of reach.
    # Never a reason for an import to fail.
    if report.imported or report.orphans_resolved:
        try:
            from .services import hub_upload

            with session_scope() as session:
                hub_upload.queue(session, report.import_id)
        except Exception:
            log.exception("hub_upload.queue_failed", import_id=report.import_id)

    return {
        "import_id": report.import_id,
        "found": report.found,
        "imported": report.imported,
        "duplicates_skipped": report.duplicates_skipped,
        "quarantined": report.quarantined,
        "orphans_resolved": report.orphans_resolved,
        "duration_ms": report.duration_ms,
        **scan,
    }


@handler("read_login_code")
async def _read_login_code(payload: dict[str, Any]) -> dict[str, Any]:
    """The manual-sale handover: read the code Telegram sent to the account being sold.

    **The code is not in what this returns.** A handler's return value becomes ``tasks.result`` —
    a JSON column, on disk, served by ``GET /tasks/{id}``, and never purged — so putting the code
    there kept every login code this app ever read, for ever. It is held in memory instead
    (`services/login_codes`) and revealed once, through an audited endpoint. What is written down
    is that a code arrived, never what it was.
    """
    from .services import login_codes
    from .services.verification import read_login_code

    report = await read_login_code(
        str(payload["phone"]),
        timeout_s=int(payload["timeout_s"]) if payload.get("timeout_s") else None,
        owner=worker_id(),
        since=float(payload["since"]) if payload.get("since") else None,
    )
    if report.code:
        login_codes.stash(report.phone, report.code)
    return {
        "phone": report.phone,
        "code_available": bool(report.code),
        "source": report.source,
        "waited_s": report.waited_s,
        "detail": report.detail,
    }


def _read_its_chats_too(payload: dict[str, Any], report: Any) -> None:
    """Queue the scan of an account's chats, when its import asked for one and it signs in.

    Asked by every task of an import that proves an account: the first check, the one through
    a fresh exit, and the one through the exit an account without one is given. The last two did
    not ask, so those accounts' chats were never read (review of 2026-12-26).
    """
    # Phase 9: an import can ask that every account which *proves it signs in* also get a
    # conversation-classification scan. The scan is a separate task — its failure is a scan
    # failure, never a verification failure.
    #
    # *Signs in*, not *sellable*: a held number and one parked behind a cloud password are
    # alive, and a clear (§237) re-reads their chats the same as any other's. Only a dead or
    # unreachable account is not dialled a second time.
    #
    # …and one whose sign-in **stopped at** the password, which is not the same thing. A
    # number that is signed in and merely has two-step enabled lists its chats perfectly well,
    # and that account verifies `ALIVE`; `NEEDS_2FA` is the *sign-in* shape (`OUTCOME_MAP`
    # says so), and `GetDialogsRequest` on a session that never finished signing in answers
    # "Two-steps verification is enabled and a password is required" — every time, by
    # construction. The liveness test alone could not tell them apart, because the map sends
    # `NEEDS_2FA` to `(ALIVE, LOCKED_2FA)`: the *number* is alive, only the session is
    # unfinished.
    #
    # Import 3 on the operator's machine (2026-11-03) was 310 sessions the registrator saved
    # at the cloud-password wall (§240): 292 scans queued, 164 failed on that one sentence
    # before this guard existed, three attempts apiece — all of it in the **verify lane**,
    # which is the width-4 lane every real proof of stock also has to pass through. Work that
    # cannot succeed was crowding out work that can.
    if (
        payload.get("scan_conversations")
        and report.liveness == "alive"
        # …nor one that signs in as another number (review I7): it is set aside, and its
        # chats are not this number's to count.
        and report.outcome not in ("needs_2fa", "wrong_number")
    ):
        from .domain.errors import ConflictError
        from .services.conversations import create_scan

        with contextlib.suppress(ConflictError), session_scope() as session:
            account = session.scalar(select(Account).where(Account.phone == report.phone))
            if account is not None:
                scan = create_scan(session, account.id)
                enqueue(
                    session,
                    "conversation_scan",
                    {"scan_id": scan.id, "store_details": False},
                    account_id=account.id,
                )


@handler("verify_account")
async def _verify_account(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.verification import verify_account

    report = await verify_account(str(payload["phone"]), owner=worker_id())
    _read_its_chats_too(payload, report)

    # `unreachable` is a fact about the network, not about the account (**D41**), so the first
    # thing to try is a *different exit* rather than a verdict. The import asks for that here;
    # a manual verify does not, because the operator has the Fresh exit button and turning a
    # nightly sweep into a re-proxy storm is the failure this guard exists to avoid.
    #
    # Exactly one retry per import-queued proof, two ways over: the idempotency key, and the
    # fact that `reproxy_and_verify` calls `verification.verify_account` **directly** — its own
    # result never comes back through this handler, so it cannot start another.
    #
    # Not for a wait Telegram named (todo.md §2b). A flood wait is not the exit's fault, and the
    # fresh exit is a different IP seconds later — one more place the same key is used, and
    # Telegram revokes a key it sees in two. The unreachable ladder asks again after the wait.
    if (
        payload.get("retry_unreachable")
        and report.outcome == "unreachable"
        and not report.retry_after_s
    ):
        with session_scope() as session:
            account = session.scalar(select(Account).where(Account.phone == report.phone))
            if account is not None:
                enqueue(
                    session,
                    "reproxy_and_verify",
                    {
                        "phone": report.phone,
                        "scan_conversations": bool(payload.get("scan_conversations")),
                    },
                    account_id=account.id,
                    idempotency_key=f"reproxy:{payload.get('import_id')}:{report.phone}",
                )
                log.info("verify.unreachable_requeued", phone=report.phone)

    # The same for an account that has no exit at all, which was not dialled (``todo.md`` §52,
    # 3): the import gives it one from a connected proxy account, in the number's own country,
    # and that task proves it through it. With none connected the answer stands.
    if payload.get("retry_unreachable") and report.outcome == "no_exit":
        from .services import provider_exits

        with session_scope() as session:
            account = session.scalar(select(Account).where(Account.phone == report.phone))
            if account is not None:
                given = provider_exits.give_one(
                    session,
                    account,
                    asked_by=f"import:{payload.get('import_id')}",
                    scan_conversations=bool(payload.get("scan_conversations")),
                )
                if given:
                    log.info("verify.exit_asked_for", phone=report.phone, provider=given)

    return {
        "phone": report.phone,
        "outcome": report.outcome,
        "liveness": report.liveness,
        "availability": report.availability,
        "detail": report.detail,
    }


@handler("watch_hand_sale")
async def _watch_hand_sale(payload: dict[str, Any]) -> dict[str, Any]:
    """Look once at the buyer's chat for an open hand sale, then decide whether to look again.

    Self-requeueing rather than a long-running loop: the worker owns one task at a time and a
    thirty-minute handler would hold a slot for the whole sale. Each pass is a few seconds of
    network and then the queue again, so a busy worker interleaves other work between passes
    and a restart simply picks up from the next one.

    **No `account_id` on the requeue, deliberately.** `claim_one` refuses to hand out two tasks
    for one account (**B23**), so tagging this with the account would block the very thing the
    operator needs next — `read_login_code` for that same number — behind a watcher polling
    every eight seconds.
    """
    from .services import hand_sale_watch

    phone = str(payload["phone"])
    result = await hand_sale_watch.watch_once(phone)

    if not result.stop:
        with session_scope() as session:
            follow = enqueue(session, "watch_hand_sale", {"phone": phone})
            follow.next_run_at = utcnow() + timedelta(seconds=hand_sale_watch.WATCH_EVERY_SECONDS)

    return {
        "phone": result.phone,
        "stage": result.stage,
        "detected": result.detected,
        "buyer_message_id": result.message_id,
        "detail": result.detail,
    }


@handler("reproxy_and_verify")
async def _reproxy_and_verify(payload: dict[str, Any]) -> dict[str, Any]:
    """Give an unreachable account a fresh kookeey exit, then verify it. A proved sign-in
    promotes it to `sellable` on its own, so no extra step is needed to "move it to sellable"."""
    from .services.reproxy import reproxy_and_verify

    report = await reproxy_and_verify(str(payload["phone"]), owner=worker_id())
    _read_its_chats_too(payload, report)
    return {
        "phone": report.phone,
        "outcome": report.outcome,
        "liveness": report.liveness,
        "availability": report.availability,
        "detail": report.detail,
    }


@handler("buyer_stats")
async def _buyer_stats(payload: dict[str, Any]) -> dict[str, Any]:
    """Each buyer's sold-rate, from the offers on record — the routing tie-break."""
    from .services.pricing import refresh_sold_rates

    with session_scope() as session:
        return {"sold_rates": refresh_sold_rates(session)}


@handler("provider_exit_and_verify")
async def _provider_exit_and_verify(payload: dict[str, Any]) -> dict[str, Any]:
    """*Change proxy → From a proxy account*, for one account: its own exit from the chosen
    provider, in its own country, tested before it is used and verified through after. An
    account no fresh exit answers for keeps the one it had (`services/provider_exits.py`)."""
    from .services.provider_exits import move_and_verify

    report = await move_and_verify(
        str(payload["phone"]), str(payload["provider"]), owner=worker_id()
    )
    _read_its_chats_too(payload, report)
    return {
        "phone": report.phone,
        "outcome": report.outcome,
        "liveness": report.liveness,
        "availability": report.availability,
        "detail": report.detail,
    }


@handler("conversation_scan")
async def _conversation_scan(payload: dict[str, Any]) -> dict[str, Any]:
    """Classify one account's conversations. One account per task, so one failure is one
    scan — never another account's problem."""
    from .services.conversations import run_scan

    report = await run_scan(
        int(payload["scan_id"]),
        store_details=bool(payload.get("store_details", False)),
        owner=worker_id(),
    )
    return {
        "scan_id": report["scan_id"],
        "total": report["total"],
        "counts": report["counts"],
    }


@handler("verify_sweep")
def _verify_sweep(payload: dict[str, Any]) -> dict[str, Any]:
    """Queue a verification per stale account. One task each, so one failure is one loss."""
    from .services.verification import stale_candidates

    limit = int(payload.get("limit", 500))
    with session_scope() as session:
        phones = stale_candidates(session, limit=limit)
        # Name the account. `claim_one` enforces per-account exclusivity (**B23**, **I6**)
        # by looking at `Task.account_id`, so a sweep that leaves it null is invisible to
        # the guard and can be claimed alongside a UI-queued verification for the same
        # account. The account lease catches it, but as an error rather than as an ordering.
        rows = {
            row.phone: row.id
            for row in session.scalars(select(Account).where(Account.phone.in_(phones)))
        }
        for phone in phones:
            enqueue(session, "verify_account", {"phone": phone}, account_id=rows.get(phone))
    return {"queued": len(phones)}


@handler("sell_run")
async def _sell_run(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.selling import run_offers

    outcome = await run_offers(
        buyer_key=str(payload["buyer"]),
        phones=[str(p) for p in payload.get("phones", [])],
        dry_run=bool(payload.get("dry_run", True)),
        limit=payload.get("limit"),
        confirm_token=payload.get("confirm_token"),
        confirm_set_hash=payload.get("confirm_set_hash"),
        # The numbers a person said yes to; absent on a run queued before they were carried.
        confirmed_phones=(
            [str(p) for p in payload["confirmed_phones"]]
            if payload.get("confirmed_phones") is not None
            else None
        ),
        seller_phone=payload.get("seller_phone") or None,
        retry_tried=bool(payload.get("retry_tried", False)),
        sign_out_at_end=bool(payload.get("sign_out_at_end", False)),
    )
    return {
        "run_id": outcome.run_id,
        "buyer": outcome.buyer_key,
        "dry_run": outcome.dry_run,
        "counts": outcome.counts(),
        "earned_cents": outcome.earned_cents,
        "stop_reason": outcome.stop_reason,
    }


@handler("check_proxies")
def _check_proxies(payload: dict[str, Any]) -> dict[str, Any]:
    from .services import proxies

    retired = revived = 0
    if "proxy_ids" not in payload:
        # Take leftovers out of service before the sweep, and in a transaction of their own.
        #
        # Both halves matter. An exit no account dials through is not carrying anything, and
        # dialling it is what made the hourly job take 6 min 18 s over 254 rows for 97
        # accounts. And this *writes*: done inside the sweep's session it would hold SQLite's
        # write lock from here until the last dial finished, which is precisely §96 — every
        # write the operator made meanwhile failing with *database is locked*. So: one short
        # transaction that commits, and only then the dialling.
        with session_scope() as session:
            retired, revived = proxies.retire_unused(session)

    with session_scope() as session:
        # Presence of the key decides the scope, not its truthiness. An explicit list means
        # "exactly these" — including an explicit *empty* list, which means none. Testing
        # `payload.get("proxy_ids")` treated `[]` as "unspecified" and fell through to every
        # exit in the system, which is the opposite of what a scoped caller asked for.
        if "proxy_ids" in payload:
            results = proxies.check_ids(session, [int(i) for i in payload["proxy_ids"]])
        else:
            # The scheduled hourly job, and any other "check every exit" caller.
            results = proxies.check_all(session)
        return {
            "checked": len(results),
            "retired": retired,
            "revived": revived,
            "failing": [f"{r.host}:{r.port}" for r in results if not r.ok],
        }


@handler("end_other_sessions")
async def _end_other_sessions(payload: dict[str, Any]) -> dict[str, Any]:
    """Sign the other devices out of one account, from its own connection (**D57**)."""
    from .services.possession import end_other_sessions_task

    return await end_other_sessions_task(
        str(payload["phone"]),
        owner=worker_id(),
        reason=str(payload.get("reason") or "requested"),
    )


@handler("scrub_account")
async def _scrub_account(payload: dict[str, Any]) -> dict[str, Any]:
    """Clear one account back to what a fresh signup looks like, and keep it signed in.

    Destructive at Telegram and never here: the credential is untouched and the account stays
    exactly as sellable as it was (``services/scrubbing``).
    """
    from .services.scrubbing import scrub_account

    return await scrub_account(
        str(payload["phone"]),
        owner=worker_id(),
        actor=str(payload.get("actor") or "operator"),
    )


@handler("reset_cloud_password")
async def _reset_cloud_password(payload: dict[str, Any]) -> dict[str, Any]:
    """Ask Telegram to remove an account's cloud password, once (**D59**)."""
    from .services.cloud_password import reset_task

    return await reset_task(
        str(payload["phone"]), owner=worker_id(), reason=str(payload.get("reason") or "requested")
    )


@handler("remove_cloud_password")
async def _remove_cloud_password(payload: dict[str, Any]) -> dict[str, Any]:
    """Remove an account's standing cloud password using the held password (todo §29)."""
    from .services.cloud_password import remove_task

    return await remove_task(
        str(payload["phone"]), owner=worker_id(), reason=str(payload.get("reason") or "requested")
    )


@handler("cancel_cloud_password_reset")
async def _cancel_cloud_password_reset(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.cloud_password import cancel_task

    return await cancel_task(str(payload["phone"]), owner=worker_id())


@handler("consistency_sweep")
def _consistency_sweep(_payload: dict[str, Any]) -> dict[str, Any]:
    """Nightly: does the database still agree with itself? (§225)"""
    from .services.consistency import sweep

    with session_scope() as session:
        return sweep(session)


@handler("read_proxy_balances")
def _read_proxy_balances(_payload: dict[str, Any]) -> dict[str, Any]:
    """Every thirty minutes, and as the vault opens: what each connected proxy account has left,
    kept in memory for the bell and an import's Review (2026-11-09)."""
    from .services.provider_accounts import read_balances

    with session_scope() as session:
        return read_balances(session)


@handler("triage_dead_tasks")
def _triage_dead_tasks(_payload: dict[str, Any]) -> dict[str, Any]:
    """Hourly: file the verdicts, retry the transient, leave the rest (§224)."""
    from .services.task_triage import triage

    with session_scope() as session:
        return triage(session)


@handler("twofa_sweep")
def _twofa_sweep(_payload: dict[str, Any]) -> dict[str, Any]:
    """Hourly: queue the cloud-password reset for every account stuck behind one (**D59**).
    Nothing dials here — each account gets its own task."""
    from .services.cloud_password import sweep

    with session_scope() as session:
        return sweep(session)


@handler("unreachable_sweep")
def _unreachable_sweep(_payload: dict[str, Any]) -> dict[str, Any]:
    """Hourly: a fresh exit and a re-verify for every account in an unreachable streak whose
    wait is up (§260). Nothing dials here — each account gets its own task."""
    from .services.unreachable import sweep

    with session_scope() as session:
        return sweep(session)


@handler("clear_sweep")
def _clear_sweep(_payload: dict[str, Any]) -> dict[str, Any]:
    """Every ten minutes, when the operator has switched it on: clear new stock (§261). Nothing
    dials here — each account gets its own `scrub_account`."""
    from .services.scrubbing import sweep

    with session_scope() as session:
        return sweep(session)


@handler("tidy_unpacked")
def _tidy_unpacked(_payload: dict[str, Any]) -> dict[str, Any]:
    from .services.incoming_deliveries import tidy_unpacked

    with session_scope() as session:
        return {"removed": tidy_unpacked(session)}


@handler("delivery_sweep")
def _delivery_sweep(_payload: dict[str, Any]) -> dict[str, Any]:
    """Every five minutes, when the operator has switched it on: accept the deliveries a
    program sent with an import key (D216). Each becomes its own `import_path`."""
    from .services.delivery_sweep import sweep

    with session_scope() as session:
        return sweep(session)


@handler("hub_handoff")
def _hub_handoff(_payload: dict[str, Any]) -> dict[str, Any]:
    """Every minute on the server with the hub connected (H-28, D234): the deliveries clients
    sent to /upload, handed on to the hub."""
    from .services.hub_handoff import sweep

    return sweep()


@handler("hub_alerts_check")
def _hub_alerts_check(_payload: dict[str, Any]) -> dict[str, Any]:
    """Every five minutes on the server with the hub connected (H-40): the hub's unseen alerts
    counted for the bell."""
    from .services.hub_alerts import check

    with session_scope() as session:
        return check(session)


@handler("hub_anchor_copy")
def _hub_anchor_copy(_payload: dict[str, Any]) -> dict[str, Any]:
    """Every hour on the server with the hub connected (H-41): the hub's daily anchors copied
    here once, a changed one noted, new ones sent off the server if the owner set where."""
    from .services.hub_anchors import copy

    with session_scope() as session:
        return copy(session)


@handler("hub_sync")
def _hub_sync(_payload: dict[str, Any]) -> dict[str, Any]:
    """Every minute, while Work from the hub is on (H-32): leases renewed and taken, files
    received and imported, results reported, the log sent. And what this desktop imported sent
    up to the hub (H-36), while Send imports to the hub is on."""
    from .services.hub_mode import sync_once

    with session_scope() as session:
        return sync_once(session)


@handler("hub_lease_renew")
def _hub_lease_renew(_payload: dict[str, Any]) -> dict[str, Any]:
    """Every two minutes, while Work from the hub is on: the leases this desk holds renewed, in a
    lane of its own (H-INTAKE-10). `hub_sync` still renews them at its turn too."""
    from .services.hub_mode import renew_once

    with session_scope() as session:
        return renew_once(session)


@handler("ai_brief")
def _ai_brief(_payload: dict[str, Any]) -> dict[str, Any]:
    """Every ten minutes: is the day's brief due on center.sabamobela.com (D221)? Written once a
    day at the owner's hour, by the default provider. Nothing dials Telegram."""
    from .services.ai import scheduled_brief

    return scheduled_brief()


@handler("bring_connections")
async def _bring_connections(_payload: dict[str, Any]) -> dict[str, Any]:
    """The member's connections on center, brought to this PC (D259)."""
    from .services import hub_mode, shared_connections

    with session_scope() as session:
        token = hub_mode._token(session)
        session.commit()
    if token is None:
        return {"skipped": "nobody here is signed in with this computer's key"}
    return await shared_connections.bring(token, actor="center")


@handler("check_for_update")
def _check_for_update(_payload: dict[str, Any]) -> dict[str, Any]:
    """Every six hours and when the vault opens: is a newer Saba Center offered? Its installer is
    fetched and checked once it has been out an hour; the window installs it. Nothing dials."""
    from .services.updates import check

    with session_scope() as session:
        return check(session)


@handler("center_keep_alive")
def _center_keep_alive(_payload: dict[str, Any]) -> dict[str, Any]:
    """Every five minutes: may everybody signed in here still use Saba Center? (D115.) A no signs
    them out; no answer for seven days does too. Nothing dials Telegram."""
    from .services.center_keepalive import run

    with session_scope() as session:
        return run(session)


@handler("possession_sweep")
def _possession_sweep(_payload: dict[str, Any]) -> dict[str, Any]:
    """Hourly: release the Waiting accounts whose day is up, and queue the reset for every
    shared account Telegram will now allow it on. Nothing dials here."""
    from .services.possession import sweep

    with session_scope() as session:
        return sweep(session)


@handler("settle_offer")
async def _settle_offer(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.settlement import settle

    offer_id = int(payload["offer_id"])
    if payload.get("by_a_person"):
        _reopen_the_persons_window(offer_id)
    result = await settle(offer_id)
    return {
        "phone": result.phone,
        "signed_out": result.signed_out,
        "sale_id": result.sale_id,
        "price_cents": result.price_cents,
        "step": result.step_reached,
    }


def _reopen_the_persons_window(offer_id: int) -> None:
    """Open the account's safety window again for a sign-out a person asked for.

    The window lives in memory and the door shuts it whatever happens. A resume queued before
    a restart found none, and a sign-out that failed relocked it, so every retry the worker
    made met safe mode and the task died (`bugs.md`, 2026-11-18, G). Only the task a person
    queued carries ``by_a_person`` (the resume, `POST /offers/{id}/settle`, and a hand-sale
    recorded with its sign-out), and only an offer the door would take is opened for: the door
    asks everything again either way.
    """
    from .infra.models import Offer
    from .services import safety
    from .services.settlement import check_sign_out_eligibility

    with session_scope() as session:
        offer = session.get(Offer, offer_id)
        if offer is None or offer.signed_out:
            return
        if check_sign_out_eligibility(session, offer).eligible:
            safety.defuse(offer.account_phone)


@handler("seller_health")
async def _seller_health(_payload: dict[str, Any]) -> dict[str, Any]:
    """Every 15 minutes: a cheap whoami per connected account, so a sign-out elsewhere shows
    up as a fact rather than as an hourly price pull failing against the wrong culprit."""
    from .services.seller_health import sweep

    return await sweep()


@handler("seller_sync")
async def _seller_sync(payload: dict[str, Any]) -> dict[str, Any]:
    """ "Sync now" for one connected account: a health check recorded as its own sync run.

    ``chats: false`` is the first sync's: the photo without the chat list (S10)."""
    from .services.seller_health import sync_one_seller

    return await sync_one_seller(str(payload["phone"]), chats=bool(payload.get("chats", True)))


@handler("seller_conversation_scan")
async def _seller_conversation_scan(payload: dict[str, Any]) -> dict[str, Any]:
    """Classify one connected account's conversations — the same pipeline inventory uses,
    metadata only, never message content — and record it as a ``sync_runs`` row so the
    account's Sync history shows it."""
    from .domain.states import SyncRunStatus
    from .infra.models import ConversationScan, SellerAccount
    from .services import sync_runs
    from .services.conversations import run_seller_scan

    scan_id = int(payload["scan_id"])
    with session_scope() as session:
        scan = session.get(ConversationScan, scan_id)
        seller = session.get(SellerAccount, scan.seller_account_id) if scan else None
        phone = seller.phone if seller is not None else None
        run_id = sync_runs.start(
            session, kind="seller_conversations", target_type="seller", target_id=phone
        ).id

    try:
        report = await run_seller_scan(
            scan_id, store_details=bool(payload.get("store_details", False)), owner=worker_id()
        )
    except (SellerBusyError, FloodWait):
        # A wait, which `_execute` turns into a deferral: the scan runs again once it is over.
        # Closed as the price pass closes a try that met a busy account (D74): completed, the
        # one account skipped, and no words in red on the Sync history for an outage that is not
        # one. Why it waits is on the task and on the account.
        with session_scope() as session:
            sync_runs.finish(session, run_id, status=SyncRunStatus.COMPLETED, skipped=1)
        raise
    except Exception as exc:
        with session_scope() as session:
            sync_runs.finish(session, run_id, status=SyncRunStatus.FAILED, failed=1, error=str(exc))
        raise

    if report.get("session_dead"):
        # Telegram has ended the account's session: nothing was read, and no retry changes that.
        # This fell through to `report["counts"]["total"]` — a KeyError on each of three tries, a
        # run left *running* for each, and *Failed: 'total'* on the first sync's screen (the setup
        # review's S2). An answer, then, as the inventory scan gives. The scan has marked the
        # account signed out (`sellers.note_signed_out`).
        from .services.seller_health import SIGNED_OUT

        with session_scope() as session:
            sync_runs.finish(
                session, run_id, status=SyncRunStatus.FAILED, failed=1, error=SIGNED_OUT
            )
        return {
            "scan_id": report["scan_id"],
            "total": 0,
            "counts": {},
            "linked": {},
            "session_dead": True,
        }

    with session_scope() as session:
        total = int(report["counts"]["total"])
        sync_runs.finish(
            session,
            run_id,
            status=SyncRunStatus.COMPLETED,
            discovered=total,
            processed=total,
            updated=total,
        )
        # The chat counts on the profile card — Chats · Bots · Groups · Channels · Unread —
        # came from the snapshot taken on connect and never moved; a scan holds the same
        # facts, fresher (D63).
        from .services.conversations import refresh_seller_dialogs

        refresh_seller_dialogs(session, scan_id)
    return {
        "scan_id": report["scan_id"],
        "total": report["total"],
        "counts": report["counts"],
        "linked": report.get("linked", {}),
    }


@handler("seller_conversation_rescan")
def _seller_conversation_rescan(_payload: dict[str, Any]) -> dict[str, Any]:
    """Hourly: queue a conversation scan for every connected, active account that is not
    already being scanned. Nothing dials here — each scan is its own task (D63)."""
    from sqlalchemy import or_ as _or

    from .domain.errors import ConflictError
    from .infra.models import SellerAccount
    from .services.conversations import create_seller_scan

    queued: list[str] = []
    with session_scope() as session:
        rows = session.scalars(
            select(SellerAccount).where(
                SellerAccount.authorized.is_(True),
                SellerAccount.active.is_(True),
                _or(
                    SellerAccount.cooldown_until.is_(None),
                    SellerAccount.cooldown_until <= utcnow(),
                ),
            )
        ).all()
        for row in rows:
            try:
                scan = create_seller_scan(session, row.id)
            except ConflictError:
                continue
            # `store_details` — the hourly pass is the *only* thing that refreshes the
            # Conversations tab, the export and the picker, and asked not to keep its rows
            # it refreshed none of them: it spent a dialog read an hour and left the table
            # showing whatever the last hand-pressed *Rescan* had found. Worse, the counts
            # it wrote afterwards were counted off rows it had not stored, so every hour it
            # reset an account's Chats · Bots · Groups · Channels to zero.
            enqueue(
                session,
                "seller_conversation_scan",
                {"scan_id": scan.id, "store_details": True},
            )
            queued.append(row.phone)
    return {"queued": queued}


@handler("sync_price_channels")
async def _sync_price_channels(_payload: dict[str, Any]) -> dict[str, Any]:
    """Near-realtime: re-read every buyer's price channels, without asking the bots. Cheap, so
    it runs every couple of minutes; the hourly ``sync_prices_all`` still asks the bots."""
    from .services.price_sync import sync_all

    report = await sync_all(channels_only=True)
    return report.as_dict()


def _pass_progress() -> Callable[[int, int, str], None] | None:
    """A pass's live progress, written to its task row as it comes to each buyer.

    The import's progress, in the same place (``Task.result["progress"]``) and for the same
    reason: the first sync's *Getting buyer prices* was one *Working…* for minutes, naming no
    buyer (the setup review's S5). A try starts with none, so an earlier try's count is not
    shown as this one's. Best effort: a write that fails never fails the pass.
    """
    task_id = _current_task_id.get()
    if task_id is None:
        return None

    def write(progress: dict[str, Any] | None) -> None:
        with contextlib.suppress(Exception), session_scope() as session:
            task = session.get(Task, task_id)
            if task is not None and task.state is TaskState.LEASED:
                # Only its own key: the task keeps what else it knows there, such as when it
                # first met its account in use (`_execute`).
                rest = {
                    key: value for key, value in (task.result or {}).items() if key != "progress"
                }
                task.result = {**rest, "progress": progress} if progress else (rest or None)

    write(None)
    return lambda done, total, current: write(
        {"done": int(done), "total": int(total), "current": str(current)[:80]}
    )


def _after_the_scan(payload: dict[str, Any]) -> None:
    """Hold a first sync's step back while the scan it reads along has not finished.

    The first sync queues the history, the prices and the books after the scan of the account's
    chats (``FIRST_SYNC_KINDS``): the history and the books read along the routes to the buyers
    the scan finds, and the prices read through an account the scan may just have found
    Telegram asking to wait. The queue keeps that order until the scan is put back — past a
    flood wait, or an account in use. Then the three ran first, the history and the books
    reading nothing, and *Try again* walked the chat list once more (the setup review's S6).

    ``after_scan`` names the scan. One that has ended, however it ended, holds nothing back.
    """
    scan_id = payload.get("after_scan")
    if not scan_id:
        return
    from .infra.models import ConversationScan
    from .services.conversations import live_task

    with session_scope() as session:
        scan = session.get(ConversationScan, int(scan_id))
        task = live_task(session, scan) if scan is not None else None
        if task is None:
            return
        now = utcnow()
        # Just after the scan's own turn when it is put back, so the queue hands it out first.
        until = (
            max(task.next_run_at, now) if task.state is TaskState.PENDING else now
        ) + SCAN_LOOK_AGAIN
    raise NotYet("waiting for the scan of this account's chats to finish", until=until)


@handler("sync_prices_all")
async def _sync_prices_all(payload: dict[str, Any]) -> dict[str, Any]:
    """Hourly: ask every buyer for its price list and read its channels."""
    from .services.price_sync import sync_all

    _after_the_scan(payload)
    report = await sync_all(progress=_pass_progress())
    return report.as_dict()


@handler("sync_buyer_books")
async def _sync_buyer_books(payload: dict[str, Any]) -> dict[str, Any]:
    """Hourly, and once on connect: mirror each connected account's own books with every buyer
    it can reach (balance, account id, counts, rank). Per account, because a buyer keeps a
    separate id and balance for each. The first sync names its account, and reads through it
    alone."""
    from .services.price_sync import sync_buyer_books

    _after_the_scan(payload)
    phone = payload.get("phone")
    report = await sync_buyer_books(progress=_pass_progress(), phone=str(phone) if phone else None)
    return report.as_dict()


def _wait_out(wait_s: int | None, *, busy: bool = False) -> None:
    """End a history read that has to wait as a wait, not as a result.

    The read keeps Telegram's wait on its report and ends there, with what it read on record
    (``buyer_history.sync_seller_history``). Returned as a result, that was the end of it: the
    task was *done*, the first sync's step read *Done · 6 problems*, and three of the owner's
    four buyers had no message on record five passes later (2026-11-29). Raised from here,
    `_execute` puts the task back past Telegram's own figure with the attempt given back, as it
    does for a scan, and the next try carries on from the page this one stopped at. An account
    in use is put back the same way, on the busy clock.

    Called last: whatever the read stored is reconciled first.
    """
    if busy:
        raise SellerBusyError("The connected account is in use by another task.")
    if wait_s:
        raise FloodWait(
            f"Telegram is asking us to wait {int(wait_s)}s before reading this account's "
            "history again.",
            retry_after_s=int(wait_s),
        )


@handler("seller_history_sync")
async def _seller_history_sync(payload: dict[str, Any]) -> dict[str, Any]:
    """On connect, and on demand: put one connected account's buyer conversations and
    price-channel posts on record — ninety days the first time, what is new after (D39)."""
    from .services.buyer_history import sync_seller_history

    _after_the_scan(payload)
    days = payload.get("days")
    report = await sync_seller_history(
        str(payload["phone"]), days=int(days) if days else None, progress=_pass_progress()
    )
    if report.messages_stored:
        _reconcile_after_history()
    _wait_out(report.wait_s, busy=report.busy)
    return report.as_dict()


@handler("sync_buyer_history")
async def _sync_buyer_history(_payload: dict[str, Any]) -> dict[str, Any]:
    """Every five minutes (**D63**): top up the buyer record of every connected account."""
    from .services.buyer_history import sync_all_history

    result = await sync_all_history()
    if result.get("messages_stored"):
        _reconcile_after_history()
    # An account in use is passed over there, and read on the next pass.
    _wait_out(result.get("wait_s"))
    return result


@handler("sync_prices")
def _sync_prices(payload: dict[str, Any]) -> dict[str, Any]:
    """Prices arrive as text the operator or the seller client supplies.

    Reads nothing on its own until the seller client can pull `/list` itself — and says so
    rather than pretending it refreshed.
    """
    from .services import buyers as buyers_service
    from .services import pricing

    text = str(payload.get("text", ""))
    if not text:
        return {"note": "no price text supplied; nothing to parse"}
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, str(payload["buyer"]))
        report = pricing.ingest_price_list(
            session, buyer, text, source=str(payload.get("source", "command"))
        )
        return {
            "buyer": report.buyer_key,
            "parsed": report.parsed,
            "updated": report.updated,
            "unparsed": len(report.unparsed),
        }


@handler("reconcile_buyer")
def _reconcile_buyer(payload: dict[str, Any]) -> dict[str, Any]:
    from .services import buyers as buyers_service
    from .services import reconciliation

    messages = [str(m) for m in payload.get("messages", [])]
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, str(payload["buyer"]))
        report = reconciliation.ingest(
            session, buyer, messages, source=str(payload.get("source", "buyer_history"))
        )
        return {
            "buyer": report.buyer_key,
            "events": report.events_parsed,
            "new_sales": report.sales_recorded,
            "revenue_cents": report.revenue_cents,
            "marked_sold": report.accounts_marked_sold,
            "unknown_to_us": report.unknown_to_us,
        }


@handler("reconcile_all")
def _reconcile_all(_payload: dict[str, Any]) -> dict[str, Any]:
    """Make the books agree with what every buyer has said since we last looked.

    Reads the buyer record the history sync keeps (**D39**) — every credit, receipt and
    refusal, with the time it was sent — and applies what is new. This is what turns a sale
    from *pending* into *verified* without a person clicking ✓, books the money on the day
    the buyer paid, and flags a number the buyer paid for that we never recorded (**D24**).
    """
    from .services import buyers as buyers_service
    from .services.reconciliation import reconcile_from_record

    out: dict[str, Any] = {
        "buyers": [],
        "messages": 0,
        "events": 0,
        "verified": [],
        "new_sales": 0,
        "blocked": [],
        "rejected": [],
        "unknown_to_us": [],
    }
    with session_scope() as session:
        for buyer in buyers_service.list_buyers(session, active_only=True):
            report = reconcile_from_record(session, buyer)
            if report is None:
                continue
            out["buyers"].append(buyer.key)
            out["messages"] += report.messages_read
            out["events"] += report.events_parsed
            out["verified"] += report.sales_verified
            out["new_sales"] += report.sales_recorded
            out["blocked"] += report.accounts_blocked
            out["rejected"] += report.accounts_rejected
            out["unknown_to_us"] += report.unknown_to_us
    if not out["buyers"]:
        out["note"] = "nothing new on record since the last pass"
    return out


def _reconcile_after_history() -> None:
    """A history sync just brought new buyer messages in; read them now rather than in six
    hours. One task per minute at most, whichever sync asks."""
    with session_scope() as session:
        enqueue(
            session,
            "reconcile_all",
            {},
            idempotency_key=f"reconcile:after-history:{utcnow().strftime('%Y%m%d%H%M')}",
        )


@handler("release_abandoned_sales")
def _release_abandoned_sales(payload: dict[str, Any]) -> dict[str, Any]:
    from .services.manual_sales import release_abandoned

    minutes = int(payload.get("older_than_minutes") or 60)
    with session_scope() as session:
        return {"released": release_abandoned(session, older_than_minutes=minutes)}


@handler("purge_sessions")
def _purge_sessions(_payload: dict[str, Any]) -> dict[str, Any]:
    from .services.retention import purge_due

    return purge_due()


@handler("cleanup_sold_accounts")
def _cleanup_sold_accounts(payload: dict[str, Any]) -> dict[str, Any]:
    from .infra.db import session_scope
    from .services.cleanup import run_cleanup_job

    dry_run = bool(payload.get("dry_run", False))
    cooldown_days = int(payload.get("cooldown_days", 7))
    with session_scope() as session:
        job = run_cleanup_job(
            session,
            dry_run=dry_run,
            cooldown_days=cooldown_days,
            actor="worker",
        )
        return {
            "job_id": job.id,
            "scanned": job.accounts_scanned,
            "eligible": job.accounts_eligible,
            "cleaned": job.accounts_cleaned,
            "skipped": job.accounts_skipped,
            "failed": job.accounts_failed,
            "reclaimed_bytes": job.reclaimed_bytes,
            "dry_run": job.dry_run,
        }


@handler("prune_login_history")
def _prune_login_history(_payload: dict[str, Any]) -> dict[str, Any]:
    from .infra.db import session_scope
    from .services import kept_sign_ins, login_history
    from .services.app_settings import value

    with session_scope() as session:
        removed = login_history.prune(session, days=int(value("login_history_days")))
        # The same daily tidy for sign-ins kept past their day (D208). Nothing reads one once
        # it has run out; this only stops them gathering.
        kept = kept_sign_ins.prune(session)
        # And conversations with the assistant past their 30 days (D221). None on a PC.
        from .services.ai import sweep as forget_old_conversations

        conversations = forget_old_conversations(session)
    return {
        "removed": removed,
        "kept_sign_ins_removed": kept,
        "ai_messages_removed": conversations,
    }


@handler("backup")
def _backup(_payload: dict[str, Any]) -> dict[str, Any]:
    from .services.app_settings import value
    from .services.backup import run_backup

    return run_backup(keep=int(value("backup_keep")))


# --- the loop --------------------------------------------------------------
#: Tasks a person is watching a spinner for. They are claimed before scheduled work, so a
#: login-code read never queues behind an hourly proxy sweep.
#:
#: ``sell_run`` was missing, which is the one an operator watches hardest. Starting a run
#: enqueues a task and the modal closes saying it began; the run row itself is not created
#: until a worker picks the task up. On a machine that had just imported a folder, that was
#: behind 15 ``verify_account`` and 17 ``reproxy_and_verify`` tasks, each dialling a SOCKS5
#: exit with a 45-second timeout — so four dry runs sat ``pending`` with ``attempts = 0``, the
#: console never opened (it waits for the run to exist), and the screen said nothing at all
#: for a quarter of an hour. The queue was working exactly as designed; the design had the
#: wrong idea about which work a person is standing over.
INTERACTIVE_KINDS = (
    "read_login_code",
    "settle_offer",
    "sell_run",
    "end_other_sessions",
    # A clear is asked for from an open drawer, with the operator watching the row: the same
    # standing-over-it work as the four above, and just as wrong to queue behind an import.
    "scrub_account",
    # And the reset, for the opposite reason: **nobody is watching it, and that is why it has
    # to be here.** §222 made it automatic, so it is queued by an hourly sweep rather than by a
    # click — and it landed in the one lane whose other members are all clicked. On 2026-09-15
    # the only live account on this installation was refused by TG GET for a cloud password,
    # the sweep queued the reset within the minute, and it then sat `pending` for fifty minutes
    # while four `scrub_account` clears went through ahead of it.
    "reset_cloud_password",
    "remove_cloud_password",
)

#: How the interactive kinds rank **against each other**, which membership alone cannot say.
#:
#: Adding `reset_cloud_password` to the set above was not enough, and the test that says so is
#: worth keeping: among equals the oldest wins, so a reset queued after eight clears still went
#: ninth. Sorting is what the operator actually needed — the reset had been pending fifty
#: minutes while the clears went through.
#:
#: Three ranks, and the reasoning is about **what is waiting on the other end**:
#:
#: * **0 — somebody is on the line.** A login code expires, a buyer is mid-sentence, a
#:   settlement is money already in flight. Nothing outranks these and nothing should.
#: * **1 — the number cannot be sold until this runs.** Cloud-password reset or removal. It is
#:   the one kind in this lane whose output is sellable stock rather than a tidier account.
#: * **2 — housekeeping on a number we already hold.** A clear and a sign-out are both worth
#:   doing promptly, which is why they are in this lane at all; neither is worth doing *before*
#:   the thing that ends a stock-out.
#:
#: Anything outside the set ranks below all three, exactly as before.
CLAIM_RANK: dict[str, int] = {
    "read_login_code": 0,
    "settle_offer": 0,
    "sell_run": 0,
    "reset_cloud_password": 1,
    "remove_cloud_password": 1,
    "end_other_sessions": 2,
    "scrub_account": 2,
}
_RANK_FLOOR = max(CLAIM_RANK.values()) + 1


#: How many candidates one claim looks at. A lane four wide has plenty of room to step over a
#: few that are held, and a claim that finds none of them free tries again on the next pass.
CANDIDATES = 20


def _candidates(session: Session, now: datetime, kinds: frozenset[str] | None) -> list[Task]:
    """The first twenty tasks a claim may take: by rank, then the oldest, then the id.

    **Asked of each kind of work by itself** (D264). One question over everything that is due
    had to read it all and sort it to find its first twenty, because the rank is worked out
    from the kind and no index holds it: 45 ms a claim with 40,000 proofs of sign-in waiting
    after an import, once for every lane on every pass, with the write lock held throughout.
    Within one kind and one state the order wanted is the order ``ix_tasks_kind_state_next_run``
    keeps, so each is asked for its own first twenty and stops there. The twenty wanted
    overall are among those, since the rank is the same for all of one kind; they are put in
    order here and only they are read in full.
    """
    if kinds is None:
        # Any kind (`run_once`): the kinds that have work open, read off the same index.
        open_kinds = session.scalars(select(Task.kind).where(Task.state.in_(_CLAIMABLE)).distinct())
        kinds = frozenset(open_kinds)
    if not kinds:
        return []
    due = session.execute(_first_due(kinds), {"now": now}).all()
    due.sort(key=lambda row: (CLAIM_RANK.get(row.kind, _RANK_FLOOR), row.next_run_at, row.id))
    wanted = [row.id for row in due[:CANDIDATES]]
    if not wanted:
        return []
    found = {task.id: task for task in session.scalars(select(Task).where(Task.id.in_(wanted)))}
    return [found[task_id] for task_id in wanted if task_id in found]


#: The states a claim reads: work not yet started, and work whose lease may have run out.
_CLAIMABLE = (TaskState.PENDING, TaskState.LEASED)


@lru_cache(maxsize=64)
def _first_due(kinds: frozenset[str]):
    """Each of these kinds' first twenty due tasks, in each state a claim reads: one question.

    Kept for each set of kinds, with the time as its one parameter. A lane asks the same
    question on every pass, and putting its parts together again each time cost more than
    asking it (1.7 ms a part, and the maintenance lane has sixty).
    """
    now = bindparam("now")
    parts = []
    for kind in sorted(kinds):
        for state in _CLAIMABLE:
            stmt = select(Task.id, Task.kind, Task.next_run_at).where(
                Task.kind == kind, Task.state == state, Task.next_run_at <= now
            )
            if kind in WAITS_OUT_A_FLOOD_WAIT:
                # A dial for an account Telegram has asked to wait is not a candidate at all
                # (review T3). In the statement rather than in the claim's loop, because only
                # twenty candidates are read: a wait can last hours and every account here
                # shares one ``api_id`` (**V5**), so after a bad morning the first twenty
                # could all be waiting — and the skip that is a reordering for a leased
                # account would be the whole queue standing still. Asked of the task's own
                # account: as a list of every waiting account it was one pass over all the
                # accounts, for each kind, in each claim.
                stmt = stmt.where(
                    or_(
                        Task.account_id.is_(None),
                        ~exists().where(Account.id == Task.account_id, Account.flood_until > now),
                    )
                )
            first = stmt.order_by(Task.next_run_at, Task.id).limit(CANDIDATES).subquery()
            parts.append(select(first.c.id, first.c.kind, first.c.next_run_at))
    return union_all(*parts)


def claim_one(
    session: Session,
    owner: str,
    *,
    kinds: frozenset[str] | None = None,
    exclude_proxies: set[int] | None = None,
    exclude_ids: Collection[int] | None = None,
) -> Task | None:
    """Claim the oldest due task whose account is not already leased (B23), and — for work
    that only dials — whose account Telegram has not asked to wait
    (:data:`WAITS_OUT_A_FLOOD_WAIT`).

    ``exclude_ids`` is **the task ids this process is already running**, and leaving it out is
    how a slow task came to be claimed twice. ``LEASE_SECONDS`` is 300; a ``scrub_account``
    that cleared 950 chats ran about nine minutes, and the skip below only passes over a
    ``LEASED`` row while its lease is still in the future. So the worker re-took its own
    in-flight task, spent an attempt the work had not failed, and held a second slot in a lane
    two wide. Task 3996 was seen at ``attempts 4/3`` — past its own ceiling, which is what a
    running task being filed as dead looks like on the way there.

    An *exclusion*, deliberately, rather than a rule that a leased row is never re-claimed: the
    lease exists so that work belonging to a process that **died** comes back, and refusing
    every leased row would strand it for ever. One process is guaranteed here — `cli.py`'s PID
    lock refuses a second — so this process's own in-flight set is the whole of the difference
    between "still working" and "gone".

    Interactive kinds go first; among equals, the oldest wins. ``kinds`` narrows the claim to
    those task kinds — what the loop passes for each lane, so that work is only ever put
    beside work its lane allows.

    ``exclude_proxies`` skips candidates whose account dials through an exit that is already
    carrying its share of in-flight work (**D74**). *Skips*, not blocks: the task stays due
    and is claimed on a later pass, so a crowded exit reorders the queue rather than stopping
    it. Twenty candidates are read, so a lane four wide has plenty of room to step over a few.
    """
    now = utcnow()
    candidates = _candidates(session, now, kinds)

    # Every account another worker is holding right now — read from all live leases, not from
    # the twenty candidates above. Read off the candidates, a leased task twenty-first in the
    # queue (or outside ``kinds``) was invisible, and the account it holds could be handed
    # out a second time. Two clients on one session file corrupt it (**I6**).
    busy_accounts = set(
        session.scalars(
            select(Task.account_id).where(
                Task.state == TaskState.LEASED,
                Task.lease_until > now,
                Task.account_id.is_not(None),
            )
        )
    )
    # ...and every account something is *dialling* right now, which is not the same set.
    #
    # The line above reads task leases, so it can only see work that **names** one account. A
    # ``sell_run`` names none — it is one task over a batch — so a run mid-offer was invisible
    # here, and this guard's own docstring was not true of it. That is how, on 2026-09-10, a
    # ``read_login_code`` was claimed for the very number run 24 was dialling: two Telethon
    # clients on one ``.session`` file, and SQLite answered the second one *"database is
    # locked"*.
    #
    # ``Account.lease_until`` is the lease every dialler takes before it connects
    # (`verification._acquire_lease`), runs included now. Read it here and a task for a number
    # something else is on is simply **not claimed yet** — it stays due, burns no attempt, and
    # comes back on a later pass. A quiet wait, which is what it always was before the lanes,
    # rather than a `ConflictError` three times over and a dead task.
    busy_accounts |= set(
        session.scalars(
            select(Account.id).where(Account.lease_owner.is_not(None), Account.lease_until > now)
        )
    )
    crowded_accounts: set[int] = set()
    if exclude_proxies:
        crowded_accounts = set(
            session.scalars(select(Account.id).where(Account.proxy_id.in_(sorted(exclude_proxies))))
        )

    for task in candidates:
        if exclude_ids and task.id in exclude_ids:
            continue  # this process is running it right now, whatever its lease says
        if task.state is TaskState.LEASED and task.lease_until and task.lease_until > now:
            continue  # still held by a live worker
        if task.state is TaskState.LEASED and task.attempts >= task.max_attempts:
            # An expired lease on a task that has spent its last attempt: the process that
            # held it died inside the handler. Re-leasing it is how a task whose handler took
            # the process down came back on every restart — attempts 4/3, 5/3 — never dead
            # and never triaged (2026-11-01 review, §5.11).
            task.state = TaskState.DEAD
            task.lease_owner = None
            task.lease_until = None
            task.last_error = task.last_error or "the lease expired after the last attempt"
            # Lost with its process: nobody knows when it stopped (review W6).
            task.finished_at = None
            session.flush()
            log.error(
                "task.dead_after_lost_lease",
                task_id=task.id,
                kind=task.kind,
                attempts=task.attempts,
            )
            continue
        if task.account_id and task.account_id in busy_accounts:
            continue
        if task.account_id and task.account_id in crowded_accounts:
            continue
        # Compare-and-set, not read-modify-write: the row is taken only if it is still exactly
        # what was read. A second claimer in the window between the read and the write — a
        # process that outlived its lock, a test's `run_once` beside the loop — gets zero rows
        # and moves on, instead of both of them executing the same task.
        taken = session.execute(
            update(Task)
            .where(
                Task.id == task.id,
                Task.state == task.state,
                Task.lease_until == task.lease_until,
            )
            .values(
                state=TaskState.LEASED,
                lease_owner=owner,
                lease_until=now + timedelta(seconds=LEASE_SECONDS),
                attempts=Task.attempts + 1,
                # This try starts now, and has not ended (review W6). The end is written
                # when the row stops being leased — `models._a_try_that_stops_running…`.
                started_at=now,
                finished_at=None,
            )
        ).rowcount
        if taken != 1:
            continue
        session.refresh(task)
        return task
    return None


class Claimed(NamedTuple):
    """One task taken off the queue, and the little the scheduler needs to know about it.

    A tuple, and the first five fields in their original order, because ``_execute(*claimed)``
    and ``claimed[1]`` are how the queue has been driven since it was written. The three
    fields after them are the balancer's — which lane the slot came out of, and which exit
    the work will dial through — and they are keyword-defaulted so every existing caller
    keeps working unchanged.
    """

    id: int
    kind: str
    payload: dict[str, Any]
    attempts: int
    max_attempts: int
    lane: str = "maintenance"
    account_id: int | None = None
    proxy_id: int | None = None


def _claim(
    owner: str,
    kinds: frozenset[str] | None = None,
    *,
    exclude_proxies: set[int] | None = None,
    exclude_ids: Collection[int] | None = None,
    session: Session | None = None,
) -> Claimed | None:
    """Take one task off the queue. The whole critical section, and nothing else.

    Kept separate from running it so several tasks can be *executed* at once while claiming
    stays strictly serial — the claim is a short database write and the run is a minute of
    network, so it is the second that needs parallelising and the first that must not be.

    ``session`` lets one fill claim several tasks inside one transaction. That matters for
    correctness, not for speed: a task flushed as ``leased`` earlier in the fill is visible to
    ``claim_one``'s own account guard on the next claim, so per-account exclusivity (**B23**)
    holds *within* a fill and not only between them.

    ``exclude_proxies`` and ``exclude_ids`` are passed straight down to :func:`claim_one`,
    which is where both are documented. They are named here rather than collected into
    ``**kwargs`` on purpose: §231 added ``exclude_ids`` to ``claim_one`` and to ``_fill``,
    and this function in the middle kept a signature that accepted neither — so every claim
    the worker attempted raised ``TypeError`` in the loop's ``except``, which logged it and
    tried again half a second later, for ever. The queue did not slow down, it stopped
    entirely — **1h29m**, 23:33:48Z to 01:02:31Z — and the only thing the operator could see
    was work sitting at *queued*.
    """
    if session is not None:
        return _claim_in(session, owner, kinds, exclude_proxies, exclude_ids)
    with session_scope() as scoped:
        return _claim_in(scoped, owner, kinds, exclude_proxies, exclude_ids)


def _claim_in(
    session: Session,
    owner: str,
    kinds: frozenset[str] | None,
    exclude_proxies: set[int] | None,
    exclude_ids: Collection[int] | None = None,
) -> Claimed | None:
    task = claim_one(
        session, owner, kinds=kinds, exclude_proxies=exclude_proxies, exclude_ids=exclude_ids
    )
    if task is None:
        return None
    proxy_id: int | None = None
    if task.account_id is not None:
        proxy_id = session.scalar(select(Account.proxy_id).where(Account.id == task.account_id))
    return Claimed(
        task.id,
        task.kind,
        dict(task.payload or {}),
        task.attempts,
        task.max_attempts,
        lane_of(task.kind).name,
        task.account_id,
        proxy_id,
    )


def declined_because(result: Any) -> str | None:
    """Why a handler declined its work, in its own words — or ``None`` when it did the work.

    ``task.skipped`` was written for the backup's answer, ``{"skipped": True, "reason": …}``,
    and read ``reason`` whenever ``skipped`` was truthy. Two other answers use the same key for
    something else, and the log paid for it (bugs.md §3):

    * the sweeps put the reason **in** the key — ``"skipped": "switched off"``, and ``""`` when
      they ran — so there was no ``reason`` to read, and every skip said ``reason: ""``;
    * a price or books pass reports a **list of notes** under ``skipped`` — a buyer or channel it
      passed over *while it worked* — so one note turned a pass that did its job into a
      warning, every minute. Those notes are not a decline. A pass that did not happen at all
      says so in ``declined`` (``SyncReport.decline``, ``HistoryReport.decline``).
    """
    if not isinstance(result, dict):
        return None
    skipped = result.get("skipped")
    if skipped is True:
        return str(result.get("reason") or "").strip() or "no reason was given"
    if isinstance(skipped, str) and skipped.strip():
        return skipped.strip()
    declined = result.get("declined")
    if isinstance(declined, str) and declined.strip():
        return declined.strip()
    return None


def extend_leases(task_id: int, account_id: int | None, *, seconds: float = LEASE_SECONDS) -> bool:
    """Push this task's lease — and its account's, if something holds one — out by ``seconds``.

    ``False`` when the task is no longer leased: finished, or cancelled by hand while it ran.
    The task lease is left alone then. The account lease is renewed regardless, because the
    thread is still dialling whatever the task row says — a cancel is not a stop.
    """
    now = utcnow()
    until = now + timedelta(seconds=seconds)
    with session_scope() as session:
        task = session.get(Task, task_id)
        still_ours = task is not None and task.state is TaskState.LEASED
        if still_ours:
            task.lease_until = until
        if account_id is not None:
            account = session.get(Account, account_id)
            if account is not None and account.lease_owner is not None:
                account.lease_until = max(account.lease_until or now, until)
    return still_ours


class _LeaseHeartbeat:
    """Renews a running task's leases on a timer, for exactly as long as the handler runs."""

    def __init__(self, task_id: int, account_id: int | None) -> None:
        self._task_id = task_id
        self._account_id = account_id
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name=f"lease-{task_id}", daemon=True)

    def __enter__(self) -> _LeaseHeartbeat:
        self._thread.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self._stop.set()
        self._thread.join(timeout=5)

    def _run(self) -> None:
        while not self._stop.wait(HEARTBEAT_SECONDS):
            try:
                extend_leases(self._task_id, self._account_id)
            except Exception as exc:  # a missed beat is a log line, never a dead task
                log.warning("task.heartbeat_failed", task_id=self._task_id, error=str(exc))


def _give_back_the_queues_choice(task: Task) -> None:
    """A run put back to wait gives back the account the queue chose for it (**D151**; the
    review of the merge of 2026-11-18, finding 4) — `balancer.take_back_the_account_it_was_given`.
    An account the operator named stays named."""
    from .services import balancer

    if balancer.take_back_the_account_it_was_given(task):
        log.info("task.account_given_back", task_id=task.id, kind=task.kind)


#: Where a task keeps the moment it first met its account in use (`Task.result`).
_BUSY_SINCE = "busy_since"


def _busy_since(result: dict[str, Any]) -> datetime | None:
    raw = result.get(_BUSY_SINCE)
    if not isinstance(raw, str):
        return None
    try:
        since = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return since if since.tzinfo is not None else since.replace(tzinfo=UTC)


def _close_the_scan_it_fills(session: Session, task: Task, why: str) -> None:
    """Close the scan row a chat-scan task that gave up was filling.

    The scan was put back to *pending* each time it met the account in use
    (`conversations._mark_waiting`), and a task that gives up never runs it again. Left
    *pending*, the row refused every scan after it — the hourly pass skipped the account each
    hour without a word and *Rescan* answered 409 — where before the cap the scan was tried
    until the account came free (the second review of the setup work).
    """
    if task.kind not in ("conversation_scan", "seller_conversation_scan"):
        return
    from .domain.states import ConversationScanStatus
    from .infra.models import ConversationScan

    scan_id = (task.payload or {}).get("scan_id")
    scan = session.get(ConversationScan, int(scan_id)) if scan_id is not None else None
    if scan is None or scan.status not in (
        ConversationScanStatus.PENDING,
        ConversationScanStatus.RUNNING,
    ):
        return
    scan.status = ConversationScanStatus.FAILED
    scan.error = why
    scan.finished_at = utcnow()


def _execute(
    task_id: int,
    kind: str,
    payload: dict[str, Any],
    attempts: int,
    max_attempts: int,
    lane: str = "maintenance",
    _account_id: int | None = None,
    _proxy_id: int | None = None,
) -> bool:
    """Run one already-claimed task and record what happened to it.

    ``lane`` is carried only so a flood wait can be reported against the lane that met it.
    The last two are the claim's, unused here, and named with an underscore so it is clear
    that accepting ``*claimed`` is the reason they exist.
    """
    func = _handlers.get(kind)
    if func is None:
        with session_scope() as session:
            failed = session.get(Task, task_id)
            assert failed is not None
            failed.state = TaskState.DEAD
            failed.last_error = f"no handler registered for {kind!r}"
        log.error("task.no_handler", task_id=task_id, kind=kind)
        return True

    token = _current_task_id.set(task_id)
    try:
        with _LeaseHeartbeat(task_id, _account_id):
            result = _call(func, payload, kind=kind, ceiling=CEILING_SECONDS.get(kind))
    except SellerBusyError:
        # Another task is holding the connected account this one needs.
        #
        # This is new with the lanes, and it is the cost of them. Before **D74** the sync lane
        # and the sell lane could not run at the same time, so a price pass simply *waited* in
        # the queue for the length of a run. Now it is claimed, meets a run holding the only
        # connected account, and — left to the generic path below — would be a **failure**:
        # `task.failed`, an attempt burned, and on the third one a dead task and a notice. The
        # outcome was always "no prices until the run ends"; the difference would be a column
        # of red where there used to be a quiet wait.
        #
        # So it is a deferral, the same shape as a flood wait: the attempt is given back and
        # the retry is pushed out past a short run's worth of conversation. Nothing is lost —
        # a price pass that runs two minutes late is a price two minutes old.
        #
        # Until a day of it (`BUSY_GIVE_UP_AFTER`), the same rule the locked vault keeps below:
        # then the task is dead, with its notice, rather than back every ninety seconds for ever.
        # The day is counted from the first time it met the account in use, kept on the task:
        # counted from when the task was made, a first-sync step that sat a day behind its scan
        # died at its first ninety-second wait, *in use for 1d* (the second review of the setup
        # work).
        with session_scope() as session:
            waiting = session.get(Task, task_id)
            assert waiting is not None
            now = utcnow()
            kept = dict(waiting.result) if isinstance(waiting.result, dict) else {}
            since = _busy_since(kept) or now
            waited = now - since
            waiting.lease_owner = None
            waiting.lease_until = None
            if waited > BUSY_GIVE_UP_AFTER:
                waiting.state = TaskState.DEAD
                waiting.last_error = (
                    f"the connected account stayed in use for {waited.days}d; giving up on "
                    "this task"
                )
                _close_the_scan_it_fills(session, waiting, waiting.last_error)
                log.error("task.busy_gave_up", task_id=task_id, kind=kind, lane=lane)
            else:
                kept[_BUSY_SINCE] = since.isoformat()
                waiting.result = kept
                waiting.state = TaskState.PENDING
                waiting.attempts = max(0, waiting.attempts - 1)  # a queue is not an attempt
                waiting.last_error = "the connected account was in use; waiting for it"
                waiting.next_run_at = utcnow() + BUSY_RETRY_AFTER
                # A run the queue gave an account is not held to it now: the next claim chooses
                # again from what is free then (finding 4 of the merge review, 2026-11-18).
                _give_back_the_queues_choice(waiting)
                log.info("task.deferred_busy", task_id=task_id, kind=kind, lane=lane)
        _current_task_id.reset(token)
        return True
    except NotYet as exc:
        # Work that reads what another task makes, put back until that task has made it: a
        # first sync's history, prices and books, behind the scan whose routes they read along
        # (`_after_the_scan`). A scan deferred past Telegram's wait used to fall behind them in
        # the queue, and they ran first and read nothing (the setup review's S6).
        with session_scope() as session:
            waiting = session.get(Task, task_id)
            assert waiting is not None
            waiting.state = TaskState.PENDING
            waiting.attempts = max(0, waiting.attempts - 1)  # a wait is not an attempt
            waiting.lease_owner = None
            waiting.lease_until = None
            waiting.last_error = exc.reason
            waiting.next_run_at = exc.until
        log.info("task.deferred_not_yet", task_id=task_id, kind=kind, lane=lane)
        _current_task_id.reset(token)
        return True
    except FloodWait as exc:
        # Telegram's own wait, met anywhere inside the handler.
        #
        # Two things were wrong with letting this fall through to the generic failure path
        # below. The task burned an attempt and came back on a 2s / 4s / 8s backoff — three
        # attempts spent inside a wait that is routinely 500 seconds long, so it was dead
        # before the wall came down. And the *rest of the lane* carried on at full width into
        # the same wall, because nothing told it: every account here shares one official
        # `api_id` (**V5**), so a wait is a fact about the installation, not about a row.
        #
        # So the task is deferred past Telegram's own figure — a wait is not an attempt — and
        # the lane is halved for the length of it, widening a slot at a time afterwards
        # (**D74**, `services/balancer`).
        seconds = max(1, int(getattr(exc, "retry_after_s", 0) or 0))
        from .services import balancer

        balancer.met_flood_wait(lane, seconds, detail=f"Telegram asked for {seconds}s")
        with session_scope() as session:
            waiting = session.get(Task, task_id)
            assert waiting is not None
            waiting.state = TaskState.PENDING
            waiting.attempts = max(0, waiting.attempts - 1)
            waiting.lease_owner = None
            waiting.lease_until = None
            waiting.last_error = f"Telegram asked us to wait {seconds}s before trying again."
            waiting.next_run_at = utcnow() + timedelta(seconds=seconds)
            _give_back_the_queues_choice(waiting)
        log.warning("task.flood_wait", task_id=task_id, kind=kind, lane=lane, seconds=seconds)
        _current_task_id.reset(token)
        return True
    except LockedError:
        # A locked vault is a fact about the operator, not about the task.
        #
        # This cost thirty-one accounts once already: a fresh import queued 31 verifications,
        # the scheduler fired them against a locked vault, and the ordinary backoff
        # (2s, 4s, 8s) burned all three attempts in seven seconds — ninety seconds before
        # the operator typed the passphrase. Every one was marked DEAD and the inventory read
        # "unverified" for three sessions afterwards.
        #
        # So it is a *deferral*: the attempt is given back, the retry is pushed out past
        # human reaction time, and only a vault that stays locked for a whole day gives up.
        with session_scope() as session:
            deferred = session.get(Task, task_id)
            assert deferred is not None
            waited = utcnow() - deferred.created_at
            deferred.lease_owner = None
            deferred.lease_until = None
            if waited > LOCKED_GIVE_UP_AFTER:
                deferred.state = TaskState.DEAD
                deferred.last_error = (
                    f"the vault stayed locked for {waited.days}d; giving up on this task"
                )
                log.error("task.locked_gave_up", task_id=task_id, kind=kind)
            else:
                deferred.state = TaskState.PENDING
                deferred.attempts = max(0, deferred.attempts - 1)  # a wait is not an attempt
                deferred.last_error = "waiting for the vault to be unlocked"
                deferred.next_run_at = utcnow() + LOCKED_RETRY_AFTER
                _give_back_the_queues_choice(deferred)
                log.info("task.deferred_locked", task_id=task_id, kind=kind)
        _current_task_id.reset(token)
        return True
    except (NoExitError, BuyersNumberError) as exc:
        # The account has no exit, so the dial would have left from this machine's own IP
        # (review T2). An answer rather than a failure, the way §258 files every refusal no
        # retry can change: the door says it before anything is queued, and this is for work
        # queued before the exit was cleared. Three attempts would find no exit three times.
        # The same for a number a buyer has, queued before it was set aside (**D140**).
        with session_scope() as session:
            declined = session.get(Task, task_id)
            assert declined is not None
            if declined.state is not TaskState.DEAD:
                declined.state = TaskState.DONE
                declined.result = {
                    "phone": payload.get("phone"),
                    "skipped": True,
                    "reason": exc.message,
                }
                declined.lease_owner = None
                declined.lease_until = None
                declined.last_error = None
        log.warning("task.skipped", task_id=task_id, kind=kind, reason=exc.message[:200])
        _current_task_id.reset(token)
        return True
    except Exception as exc:
        with session_scope() as session:
            failed = session.get(Task, task_id)
            assert failed is not None
            failed.last_error = str(exc)
            failed.lease_owner = None
            failed.lease_until = None
            stopped = isinstance(exc, TaskRanTooLong) and kind in _STOPPED_IS_FINAL
            if attempts >= max_attempts or stopped:
                failed.state = TaskState.DEAD
            else:
                failed.state = TaskState.PENDING
                failed.next_run_at = utcnow() + timedelta(seconds=min(60, 2**attempts))
        log.error("task.failed", task_id=task_id, kind=kind, attempt=attempts, error=str(exc))
        _current_task_id.reset(token)
        return True

    with session_scope() as session:
        done = session.get(Task, task_id)
        assert done is not None
        # Cancelled by hand while it ran (`cancel_task`): the thread could not be stopped, so
        # the work happened — but the row says what the operator decided, and it stays dead
        # rather than being rewritten as a success a moment later.
        cancelled = done.state is TaskState.DEAD
        if not cancelled:
            done.state = TaskState.DONE
            done.result = result
            done.lease_owner = None
            done.lease_until = None
            done.last_error = None
    if cancelled:
        log.info("task.finished_after_cancel", task_id=task_id, kind=kind)
        _current_task_id.reset(token)
        return True
    # A handler that declined the work finished cleanly, but it did not do the thing. Logging
    # both as `task.done` is how an empty `data/backups/` sat behind a green log for days.
    reason = declined_because(result)
    if reason is not None:
        log.warning("task.skipped", task_id=task_id, kind=kind, reason=reason[:200])
    else:
        log.info("task.done", task_id=task_id, kind=kind)
    _current_task_id.reset(token)
    return True


def run_once(owner: str | None = None) -> bool:
    """Claim and run at most one task. Returns True when something ran.

    The single-task door, unchanged: tests drive the queue through this, and so does every
    caller that wants one thing to happen and then to look at the result.
    """
    owner = owner or worker_id()
    claimed = _claim(owner)
    if claimed is None:
        return False
    return _execute(*claimed)


def _batch_size() -> int:
    """The verify lane's width, under the name it had before there were lanes.

    The loop does not call this any more — there is no single width to call, there are seven,
    and ``_fill`` reads each lane's own. It stays because "how many accounts verify at once"
    is what every caller that ever asked this meant, and that is still one number with one
    answer. A test that monkeypatches it is patching the old knob and changing nothing; the
    width to set now is ``verify_concurrency``, which this reads.
    """
    from .lanes import BY_NAME

    return configured_width(BY_NAME["verify"])


class _InFlight(NamedTuple):
    """What is running right now, in the shape the fill needs to read it."""

    by_lane: dict[str, dict[str, int]]
    proxies: dict[str, list[int | None]]
    total: int
    ids: frozenset[int]
    """The task ids this process is running. ``_claim`` must not hand any of them out again —
    see :func:`claim_one`."""


def _snapshot(running: Mapping[Any, Claimed]) -> _InFlight:
    by_lane: dict[str, dict[str, int]] = {}
    proxies: dict[str, list[int | None]] = {}
    for claimed in running.values():
        counts = by_lane.setdefault(claimed.lane, {})
        counts[claimed.kind] = counts.get(claimed.kind, 0) + 1
        proxies.setdefault(claimed.lane, []).append(claimed.proxy_id)
    return _InFlight(
        by_lane=by_lane,
        proxies=proxies,
        total=len(running),
        ids=frozenset(claimed.id for claimed in running.values()),
    )


#: Consecutive failed claims before the worker stops calling itself running. At
#: ``POLL_SECONDS`` this is about five seconds. One failure is a locked database under load
#: and recovers by itself; ten in a row without a single success between them is not a busy
#: installation, it is a worker that cannot take work at all.
CLAIM_STALL_AFTER = 10

#: How many consecutive failures between log lines, once the first has been written. The
#: §231 break wrote ``worker.crash`` every half-second (``POLL_SECONDS``) from 23:33:48Z to
#: 01:02:31Z — **6,152 identical lines**, counted in ``run.logs``, in a file that reached nine
#: megabytes. The fault deserves a line; it does not deserve that one line six thousand times.
CLAIM_LOG_EVERY = 120

_claim_failures = 0
"""Claims that have raised in a row. Zero whenever the last attempt reached the database."""

_claim_error: str = ""
"""What the most recent one said, for whoever asks why the worker is not claiming."""


def claim_stall() -> str:
    """Why the worker is not taking work, or ``""`` when it is taking work normally.

    The gap this fills is the reason §231 cost 1h29m rather than two minutes. The loop is
    built never to die — one bad task must not stop the queue — so it catches everything the
    claim throws and comes round again. That is right for a task that fails. It is wrong as a
    *health signal*: a claim that raises on every single pass leaves the loop alive and
    spinning, ``worker_is_running()`` true because the asyncio task is not done, and the
    heartbeat fresh because the scheduler tick is on its own path and kept working. Three
    green lights over a worker that had not claimed a thing in an hour and a half.

    So liveness is measured here by whether the claim *works*, not by whether the loop is
    turning. ``/health`` reads this, and the import panel already has the right sentence
    waiting for it — *"Queued, but nothing is running it"* — which it could never reach while
    ``worker_running`` was true.
    """
    return _claim_error if _claim_failures >= CLAIM_STALL_AFTER else ""


def _claim_succeeded() -> None:
    """The claim reached the database. Whether it found work is not this function's business.

    An empty fill is a healthy fill — most of them are, on a quiet installation.
    """
    global _claim_failures, _claim_error
    if _claim_failures:
        if _claim_failures >= CLAIM_STALL_AFTER:
            log.info("worker.claim_recovered", after=_claim_failures, error=_claim_error)
        _claim_failures = 0
        _claim_error = ""


def _claim_failed(exc: Exception) -> None:
    """The claim raised. Count it, and say so at a rate a person can read."""
    global _claim_failures, _claim_error
    _claim_failures += 1
    _claim_error = str(exc)
    if _claim_failures == 1 or _claim_failures % CLAIM_LOG_EVERY == 0:
        log.error(
            "worker.crash",
            error=_claim_error,
            stage="claim",
            consecutive=_claim_failures,
            stalled=_claim_failures >= CLAIM_STALL_AFTER,
        )


def _exclusive_waiting(session: Session) -> bool:
    """Is there work due that needs the machine to itself?

    Asked once per pass, and only while something is running: when nothing is, the exclusive
    lane is claimed like any other and this costs nothing. It is what turns "runs alone" into
    a *drain* — new work stops being admitted, the lanes empty, and the backup then finds the
    quiet it needs rather than waiting for a gap a busy installation never has.
    """
    return (
        session.scalar(
            select(Task.id)
            .where(
                Task.kind.in_(sorted(EXCLUSIVE_KINDS)),
                Task.state.in_([TaskState.PENDING, TaskState.LEASED]),
                Task.next_run_at <= utcnow(),
            )
            .limit(1)
        )
        is not None
    )


def _per_exit() -> int:
    """The most stock accounts dialled through one exit at once. ``0`` turns it off."""
    from .services import app_settings

    try:
        return max(0, int(app_settings.value("verify_per_exit")))
    except Exception:  # pragma: no cover - a bad setting must not stop the scheduler
        return 2


def _a_run_is_going(in_flight: _InFlight) -> bool:
    """Is the sell lane carrying anything? A drain must not begin under a run."""
    return any(in_flight.by_lane.get("sell", {}).values())


def _an_import_is_going(in_flight: _InFlight) -> bool:
    """Is a folder being copied? A drain does not begin under one either (**D264**)."""
    return any(in_flight.by_lane.get("import", {}).values())


#: The two kinds a drain lets through (review **W4**): the login-code read and a sale's
#: sign-out. A buyer is on the other end of both — a code is good for minutes, and a buyer
#: that finds our session still on the number blocks the sale — and a drain can last as long
#: as the longest task already running. That was an import, of any length, until a drain
#: stopped beginning under one (**D264**); it is now a check of exits, ten minutes at the worst.
#:
#: Named, not "the interactive lane": the rest of that lane is scrubs, sign-outs of other
#: devices and password resets, which lose nothing by waiting and can be queued a hundred
#: at a time. Those would keep the backup out for an hour.
NOT_HELD_BY_A_DRAIN = frozenset(
    {
        "read_login_code",
        "settle_offer",
        # H-INTAKE-10: one HTTP call that touches no file. A drain waits for the longest task
        # running, up to an import's twenty minutes, and a lease lasts ten.
        "hub_lease_renew",
    }
)


#: The lanes that take nothing new while a backup waits for the folder being copied
#: (**D264**). Each is long work the backup would have to wait for again: the next folder, and
#: a run, under which a drain never begins. Everything else goes on — the checks, the prices,
#: the buyers' chats — which is the whole difference from a drain. Under a run that is already
#: going nothing is held, the folders included: a backup falls due every hour and a run lasts
#: several, so a hold begun under one would keep every folder out for the rest of it.
HELD_WHILE_A_FOLDER_ENDS = frozenset({"import", "sell"})


def _exclusive_is_running(in_flight: _InFlight) -> bool:
    """Has the work that needs the machine to itself already started?"""
    return any(in_flight.by_lane.get(lane.name, {}).values() for lane in LANES if lane.exclusive)


def _fill(owner: str, in_flight: _InFlight) -> list[Claimed]:
    """Claim whatever the lanes have room for. Serial, short, and runs in a thread.

    One transaction for the whole fill, so a task leased earlier in it is visible to
    ``claim_one``'s account guard later in it (**B23**).

    The important property is a negative one: **a lane that is full contributes no kinds to
    any claim**, so its backlog is invisible to every other lane. That is what makes an import
    begin while four hundred verifications are queued ahead of it — not a priority that
    happens to work out, but head-of-line blocking being structurally absent.
    """
    from .services import balancer

    claimed: list[Claimed] = []
    with session_scope() as session:
        draining = False
        waiting_for_the_import = False
        if in_flight.total == 0:
            # The machine is quiet. If something wants it to itself, this is its moment.
            exclusive = _claim(owner, EXCLUSIVE_KINDS, session=session, exclude_ids=in_flight.ids)
            if exclusive is not None:
                return [exclusive]
        elif _exclusive_waiting(session) and not _a_run_is_going(in_flight):
            # Draining: admit nothing new until the lanes are empty. Never under a run —
            # a run is hours of conversation, and a backup falling due in its first minute
            # used to stop every lane for the rest of it: the login-code read for an open
            # hand sale, the settlements, the verifies and the price passes all sat
            # *pending* until the last number had been offered (2026-11-01 review, §5.1).
            # The backup waits for the run instead; nothing else waits for the backup.
            if _exclusive_is_running(in_flight):
                # It has the machine. Nothing beside it, whoever is waiting: it is copying
                # the data folder, and a code read beside it writes a session file.
                return []
            if _an_import_is_going(in_flight):
                # Nor under an import (D264). A folder of 40,000 pairs is the better part of
                # an hour, a queue of twelve is all afternoon, and a drain begun in the first
                # minute held the checks, the prices and the buyers' chats for the rest of it
                # (the owner's PC, 2026-12-23: 24 minutes and 14 tasks waiting, `bugs.md`).
                # The backup waits for the folder being copied, and the next folder waits
                # for the backup: the import lane takes nothing new, so it is empty when this
                # one ends, and the drain begins then. The next *run* waits with it (review,
                # 2026-12-23): a run begun in this wait is hours the backup then waits for,
                # and a folder that ends under a run lets the next folder in, so the backup
                # lost its turn at every folder that ended under one.
                waiting_for_the_import = True
            else:
                # …except what a buyer is waiting on, while the lanes are still emptying
                # (review W4). The backup starts when those have finished too.
                draining = True

        per_exit = _per_exit()
        for lane in LANES:
            if lane.exclusive:
                continue  # handled above, and only when nothing else is running
            if waiting_for_the_import and lane.name in HELD_WHILE_A_FOLDER_ENDS:
                continue  # the next folder and the next run: all a waiting backup holds
            lane_kinds = lane.kinds & NOT_HELD_BY_A_DRAIN if draining else lane.kinds
            if not lane_kinds:
                continue
            lane_flight = dict(in_flight.by_lane.get(lane.name, {}))
            # The connected accounts the runs in flight were given (D151): with the run rows,
            # what a new run may not have. Grows as this pass gives runs theirs.
            promised = (
                balancer.promised_to_runs(session, in_flight.ids) if lane.name == "sell" else set()
            )
            admission = balancer.admit(
                session,
                lane,
                configured=configured_width(lane),
                running=lane_flight,
                promised=promised,
            )
            lane_proxies = list(in_flight.proxies.get(lane.name, []))
            while True:
                kinds = admission.claimable(lane_kinds, lane_flight)
                if not kinds:
                    break
                crowded = (
                    balancer.crowded_exits(lane_proxies, per_exit=per_exit)
                    if lane.name == "verify"
                    else set()
                )
                # A run that names an account already selling, or already given to a run in
                # flight, stays queued until that account is free: claimed now it would be
                # refused, and a run is tried once.
                waiting = (
                    balancer.runs_waiting_for_their_account(session, promised)
                    if "sell_run" in kinds
                    else frozenset()
                )
                task = _claim(
                    owner,
                    kinds,
                    exclude_proxies=crowded,
                    exclude_ids=in_flight.ids | waiting,
                    session=session,
                )
                if task is None:
                    break
                if task.kind == "sell_run":
                    # Its account, chosen here and written on its row, so two runs claimed in
                    # one pass never both pick the same one (D151) — chosen afresh, not the one
                    # an earlier claim chose before the run was put back (finding 4 of the
                    # merge review, 2026-11-18).
                    given = balancer.give_a_run_its_account(session, task.id, promised)
                    if task.payload.get("seller_phone") != given:
                        task = task._replace(payload={**task.payload, "seller_phone": given})
                claimed.append(task)
                lane_flight[task.kind] = lane_flight.get(task.kind, 0) + 1
                lane_proxies.append(task.proxy_id)
    return claimed


async def loop(stop: asyncio.Event) -> None:
    """Claim serially, run in lanes, and refill a slot the moment it empties.

    An import of a thousand accounts queues a thousand proofs of sign-in, and each one dials
    Telegram through a SOCKS5 exit. Run one at a time — which is what this loop did before
    §148 — and that is the whole of the operator's four-to-five hours: the files themselves
    are **43 seconds** for a thousand accounts, measured. The work is network latency, so it
    parallelises almost perfectly and costs nothing but sockets.

    What §148 built was a *batch*, and a batch has two faults this does not have (**D74**):

    * **It claimed one class of work at a time.** An import is not a batchable kind, so while
      one ran the loop claimed nothing else at all, and a run pressed during it could not
      start. Reverse the order and it is the same wall from the other side: a ``sell_run`` is
      minutes of conversation and held the batch window open, so an import queued behind it
      waited for the buyer to finish talking. *"Import numbers while a run sells"* was
      impossible in either direction — not because any of it was unsafe, but because the queue
      had one door.
    * **It waited for the whole batch.** Three verifications finishing in four seconds left
      three slots idle until the fourth one's forty-five-second timeout expired.

    So: a lane per kind of work, each with its own width (:mod:`app.server.lanes`); a fill
    that asks only the lanes with room in them; and ``asyncio.wait(..., FIRST_COMPLETED)``, so
    a finished task's slot is refilled on the next pass rather than at the end of whichever
    batch it happened to be in.

    Claiming is unchanged — one short write, ``claim_one``'s per-account guard (**B23**) and
    its lease semantics exactly as they were. Only the running is parallel, because that is
    the part that is a minute of network.
    """
    owner = worker_id()
    _claim_succeeded()  # a restarted loop does not inherit the last one's stall
    log.info(
        "worker.started",
        owner=owner,
        lanes=",".join(f"{lane.name}:{configured_width(lane)}" for lane in LANES),
    )
    running: dict[asyncio.Future, Claimed] = {}
    ticks = 0
    while not stop.is_set():
        ticks += 1
        if ticks % SCHEDULER_EVERY_TICKS == 1:
            try:
                await asyncio.to_thread(tick_scheduler)
            except Exception as exc:
                _scheduler_failed(exc)
            else:
                _scheduler_succeeded()

        try:
            for claimed in await asyncio.to_thread(_fill, owner, _snapshot(running)):
                future = asyncio.ensure_future(asyncio.to_thread(_execute, *claimed))
                running[future] = claimed
        except Exception as exc:  # the loop must never die — but it must admit it is stuck
            _claim_failed(exc)
        else:
            _claim_succeeded()

        if not running:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=POLL_SECONDS)
            continue

        # Wake on the first task to finish, or after a poll — whichever comes first. The
        # timeout is what lets a lane that was empty a moment ago pick work up while the other
        # lanes are still busy; without it the loop would look again only when something
        # ended, and an idle lane would be waiting on a lane it has nothing to do with.
        done, _pending = await asyncio.wait(
            set(running), timeout=POLL_SECONDS, return_when=asyncio.FIRST_COMPLETED
        )
        for future in done:
            finished = running.pop(future, None)
            # `_execute` records its own failures, so an exception here is the thread
            # machinery itself — worth a line, never worth taking the other lanes down for.
            error = future.exception()
            if error is not None:  # pragma: no cover - defensive
                log.error(
                    "worker.crash",
                    error=str(error),
                    stage="execute",
                    kind=finished.kind if finished else "?",
                )

    # The loop was asked to stop — `Stop Saba Center`, Ctrl+C, a restart from the app. Said
    # before the wait below, because the wait may never finish: the window's own fallback
    # ends the process two and a half seconds after it asks (`services/window.py`).
    note_stop_asked()
    if running:
        # A lease outlives the process, so nothing is lost either way — but a run three
        # seconds from writing a sale should be allowed to write it.
        with contextlib.suppress(Exception):
            await asyncio.wait(set(running), timeout=SHUTDOWN_GRACE_SECONDS)
    log.info("worker.stopped", owner=owner)


_scheduler_failures = 0
"""Scheduler ticks that have raised in a row. Zero whenever one reached the end."""


def _scheduler_failed(exc: Exception) -> None:
    """A tick that raised used to vanish into ``contextlib.suppress`` — every tick, for ever,
    with a frozen heartbeat as the only evidence. One line on the first failure and one every
    ``CLAIM_LOG_EVERY`` after that: the claim path's own rule."""
    global _scheduler_failures
    _scheduler_failures += 1
    if _scheduler_failures == 1 or _scheduler_failures % CLAIM_LOG_EVERY == 0:
        log.error("scheduler.tick_failed", failures=_scheduler_failures, error=str(exc)[:300])


def _scheduler_succeeded() -> None:
    global _scheduler_failures
    _scheduler_failures = 0


def tick_scheduler() -> list[str]:
    """Enqueue whatever periodic work is due. Cheap; runs every few seconds."""
    from .jobs import schedule_due

    with session_scope() as session:
        return schedule_due(session)


def _stop_asked_path() -> Path:
    return get_settings().data_dir / STOP_ASKED_FILE


def note_stop_asked() -> None:
    """Leave the mark that this stop was asked for (:data:`STOP_ASKED_FILE`). Never raises:
    a mark that could not be written costs one attempt on whatever was running, and a stop
    must not fail on it."""
    path = _stop_asked_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(utcnow().isoformat(), encoding="utf-8")
    except OSError as exc:
        log.warning("worker.stop_mark_not_written", error=str(exc)[:200])


def _take_stop_mark() -> bool:
    """Was the last stop asked for? Read once and removed: a mark speaks for one stop, and
    one left behind would forgive the crash after it."""
    try:
        _stop_asked_path().unlink()
    except FileNotFoundError:
        return False
    except OSError as exc:
        log.warning("worker.stop_mark_not_removed", error=str(exc)[:200])
        return False
    return True


def recover_stale_leases() -> int:
    """Startup recovery: give back the leases a dead process left behind.

    There are two kinds, and until now only the first was collected. Returns the count of the
    first, which is what the startup line reports.

    **Task** leases are given back whatever their expiry says, since the 2026-11-01 review
    (they used to wait for the expiry, which the lock on ``serve.lock`` had already proved
    pointless).

    **But not a lease lost on the task's last attempt** (review **W2**). That change gave
    every leased row back as *pending* without reading ``attempts``, which undid the rule
    made beside it: ``claim_one`` files an expired lease on a spent task as dead, and after
    this ran there was no leased row left for it to see. A task whose handler takes the app
    down was handed out again at every start — attempts 4/3, 5/3 — for ever. The rule is
    applied here now, where the row is found.

    **And a stop is not an attempt.** A stop the app was asked for leaves a mark
    (:data:`STOP_ASKED_FILE`); when it is there, each interrupted task is given its attempt
    back before the rule is read, the way a wait and a queue already are. A crash, a power
    cut and a forced close leave none, and the attempt stands.

    **Except for work that is tried once** (:data:`TRIED_ONCE`, **D150**). A run given its
    one attempt back is a run that starts by itself at the next start; it is filed dead
    instead, mark or no mark, and says to start it again from Inventory.

    **Account** leases are given back whatever their expiry says, because nothing can be
    holding one when this process starts: the lease is taken inside a running dial and given
    back in that dial's ``finally``, so one that survived a restart belonged to a process that
    is gone. (One app, one data directory — the same assumption the exclusive lane is built
    on.) Leaving it used to cost only a `ConflictError` on the next dial of that number. Now
    that both `claim_one` and `selling.hold_for_the_offer` read it, a stale one would keep that
    number's work off the queue and refuse to offer it — for up to twenty-two minutes after a
    run interrupted mid-offer, which on this machine means every power cut.
    """
    asked = _take_stop_mark()
    with session_scope() as session:
        # Every leased task, not only the expired ones: the same reasoning as the account
        # leases below. The lock on `serve.lock` proves no other process is running, so a lease
        # that survived a restart belonged to one that is gone — and waiting out its five minutes
        # held an import, a run or a login-code read for no reason.
        stale = session.scalars(select(Task).where(Task.state == TaskState.LEASED)).all()
        for task in stale:
            task.lease_owner = None
            task.lease_until = None
            # Tried once: its one attempt is not given back, or the next start would begin it
            # again by itself — a run with nobody there (D150).
            once = task.kind in TRIED_ONCE or task.max_attempts <= 1
            if asked and not once:
                task.attempts = max(0, task.attempts - 1)  # being closed is not an attempt
            if task.attempts < task.max_attempts and not once:
                task.state = TaskState.PENDING
                continue
            # The process went down, unasked, while this was on its last attempt. Queued
            # again it would be attempt 4 of 3, and if it is what took the app down, it would
            # be that at every start. Or it is work that is never tried twice, asked or not.
            if task.kind == "sell_run":
                said = RUN_NOT_STARTED_AGAIN
            elif once:
                said = (
                    "The app closed during this task, which is tried only once; it was not "
                    "started again."
                )
            else:
                said = (
                    "The app stopped, without being asked to, during this task's last try "
                    f"({task.attempts} of {task.max_attempts}). It was not started again, in "
                    "case it is what stops the app. If it was a power cut or a forced close, "
                    "try it again."
                )
            task.state = TaskState.DEAD
            task.last_error = said
            log.error(
                "task.dead_after_lost_lease",
                task_id=task.id,
                kind=task.kind,
                attempts=task.attempts,
            )
        # Each of these tries stopped when the app did, and nobody knows when that was. The
        # end is left empty rather than stamped with this start-up — which would say a
        # two-minute verify ran all night (review W6).
        for task in stale:
            task.finished_at = None

        abandoned = session.scalars(select(Account).where(Account.lease_owner.is_not(None))).all()
        for account in abandoned:
            account.lease_owner = None
            account.lease_until = None
        if abandoned:
            log.info("startup.accounts_given_back", count=len(abandoned))
        return len(stale)


#: How long a finished task is kept. Nothing reads one older than a day or two — the Lanes
#: panel asks about the last hour, the timing report about the last day, and an import's
#: health scan falls back to the account's own verdict when its task is gone — so two weeks
#: is for a person looking back, not for the app.
KEEP_FINISHED_TASKS_DAYS = 14

#: How many rows one clean-up statement removes. SQLite has one writer; the first clean-up on
#: a machine a year old is hundreds of thousands of rows, and one statement would hold that
#: writer — and every sale waiting to be written — for all of them.
PRUNE_BATCH = 2000


def prune_finished_tasks(*, keep_days: int = KEEP_FINISHED_TASKS_DAYS) -> int:
    """Remove the tasks that are over and old. Returns how many went (review **W5**).

    Nothing removed a task row once its work was done: the sixty-second price pass alone
    writes 1,440 a day, and the queue's own questions are asked of this table all day. A
    finished task is machinery, not evidence — what it did is on the account, in the audit
    trail and in the log.

    Kept, whatever their age: work still to run or running; a task that gave up and that
    **nobody has looked at** (the bell counts those); the newest task of each kind and the
    newest that *worked*, so a job can still say when it last did (`jobs.last_outcome`).

    In pieces, each its own transaction, so a sale is never waiting behind the clean-up.
    """
    cutoff = utcnow() - timedelta(days=keep_days)
    removed = 0
    while True:
        with session_scope() as session:
            newest = select(func.max(Task.id)).group_by(Task.kind)
            newest_that_worked = (
                select(func.max(Task.id)).where(Task.state == TaskState.DONE).group_by(Task.kind)
            )
            ids = session.scalars(
                select(Task.id)
                .where(
                    Task.updated_at < cutoff,
                    or_(
                        Task.state == TaskState.DONE,
                        and_(Task.state == TaskState.DEAD, Task.acknowledged_at.is_not(None)),
                    ),
                    Task.id.not_in(newest),
                    Task.id.not_in(newest_that_worked),
                )
                .order_by(Task.id)
                .limit(PRUNE_BATCH)
            ).all()
            if not ids:
                break
            session.execute(delete(Task).where(Task.id.in_(ids)))
            removed += len(ids)
    if removed:
        log.info("tasks.pruned", count=removed, older_than_days=keep_days)
    return removed


async def run_task_now(kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Run a handler inline. Used by the CLI, never by the API.

    Goes through :func:`_call` so an async handler is actually awaited. Handing the raw
    coroutine to ``to_thread`` returned it un-awaited, so every async task this ran did
    nothing at all and reported success.
    """
    return await asyncio.to_thread(_call, _handlers[kind], payload)
