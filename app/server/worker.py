"""The durable worker: a leased task table and one asyncio consumer.

Leases rather than locks — a crashed process's work expires and is reclaimed, which is
how a run survives a restart (I9). P0 has one task kind (``import_path``); verification,
price sync and selling plug into the same loop in later phases.

Nothing that talks to Telegram or a buyer ever runs inside an HTTP request.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import socket
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .domain.states import TaskState
from .infra.db import session_scope, utcnow
from .infra.logging import get_logger
from .infra.models import Task
from .services.importing import Importer, validate_source

log = get_logger("worker")

LEASE_SECONDS = 300
POLL_SECONDS = 0.5

Handler = Callable[[dict[str, Any]], dict[str, Any]]
_handlers: dict[str, Handler] = {}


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
            return existing
    task = Task(kind=kind, payload=payload, idempotency_key=idempotency_key, account_id=account_id)
    session.add(task)
    session.flush()
    return task


# --- handlers --------------------------------------------------------------
@handler("import_path")
def _import_path(payload: dict[str, Any]) -> dict[str, Any]:
    source = validate_source(str(payload["source_path"]))
    report = Importer().run(Path(source), note=payload.get("note"))
    return {
        "import_id": report.import_id,
        "found": report.found,
        "imported": report.imported,
        "duplicates_skipped": report.duplicates_skipped,
        "quarantined": report.quarantined,
        "orphans_resolved": report.orphans_resolved,
        "duration_ms": report.duration_ms,
    }


# --- the loop --------------------------------------------------------------
def claim_one(session: Session, owner: str) -> Task | None:
    """Claim the oldest due task whose account is not already leased (B23)."""
    now = utcnow()
    candidates = session.scalars(
        select(Task)
        .where(
            Task.state.in_([TaskState.PENDING, TaskState.LEASED]),
            Task.next_run_at <= now,
        )
        .order_by(Task.next_run_at, Task.id)
        .limit(20)
    ).all()

    busy_accounts = {
        t.account_id
        for t in candidates
        if t.account_id and t.state is TaskState.LEASED and t.lease_until and t.lease_until > now
    }

    for task in candidates:
        if task.state is TaskState.LEASED and task.lease_until and task.lease_until > now:
            continue  # still held by a live worker
        if task.account_id and task.account_id in busy_accounts:
            continue
        task.state = TaskState.LEASED
        task.lease_owner = owner
        task.lease_until = now + timedelta(seconds=LEASE_SECONDS)
        task.attempts += 1
        session.flush()
        return task
    return None


def run_once(owner: str | None = None) -> bool:
    """Claim and run at most one task. Returns True when something ran."""
    owner = owner or worker_id()
    with session_scope() as session:
        task = claim_one(session, owner)
        if task is None:
            return False
        task_id, kind, payload, attempts, max_attempts = (
            task.id,
            task.kind,
            dict(task.payload or {}),
            task.attempts,
            task.max_attempts,
        )

    func = _handlers.get(kind)
    if func is None:
        with session_scope() as session:
            failed = session.get(Task, task_id)
            assert failed is not None
            failed.state = TaskState.DEAD
            failed.last_error = f"no handler registered for {kind!r}"
        log.error("task.no_handler", task_id=task_id, kind=kind)
        return True

    try:
        result = func(payload)
    except Exception as exc:
        with session_scope() as session:
            failed = session.get(Task, task_id)
            assert failed is not None
            failed.last_error = str(exc)
            failed.lease_owner = None
            failed.lease_until = None
            if attempts >= max_attempts:
                failed.state = TaskState.DEAD
            else:
                failed.state = TaskState.PENDING
                failed.next_run_at = utcnow() + timedelta(seconds=min(60, 2**attempts))
        log.error("task.failed", task_id=task_id, kind=kind, attempt=attempts, error=str(exc))
        return True

    with session_scope() as session:
        done = session.get(Task, task_id)
        assert done is not None
        done.state = TaskState.DONE
        done.result = result
        done.lease_owner = None
        done.lease_until = None
        done.last_error = None
    log.info("task.done", task_id=task_id, kind=kind)
    return True


async def loop(stop: asyncio.Event) -> None:
    owner = worker_id()
    log.info("worker.started", owner=owner)
    while not stop.is_set():
        try:
            ran = await asyncio.to_thread(run_once, owner)
        except Exception as exc:  # pragma: no cover - the loop must never die
            log.error("worker.crash", error=str(exc))
            ran = False
        if not ran:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=POLL_SECONDS)
    log.info("worker.stopped", owner=owner)


def recover_stale_leases() -> int:
    """Startup recovery: expire leases a dead process left behind."""
    now = utcnow()
    with session_scope() as session:
        stale = session.scalars(
            select(Task).where(Task.state == TaskState.LEASED, Task.lease_until < now)
        ).all()
        for task in stale:
            task.state = TaskState.PENDING
            task.lease_owner = None
            task.lease_until = None
        return len(stale)


async def run_task_now(kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Run a handler inline. Used by the CLI, never by the API."""
    func = _handlers[kind]
    return await asyncio.to_thread(func, payload)
