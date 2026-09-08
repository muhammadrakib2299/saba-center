"""Every background synchronisation pass, recorded so it can be seen and retried.

A ``sync_runs`` row is opened when a pass starts and closed with its counts when it ends, so
*"Synced 2 min ago · next in 13 min · Healthy"* on a card and the full run history behind a
**Retry** both read from the database rather than from the log. The functions here take a
session and leave the transaction to the caller, because a pass that spans several
transactions (a health sweep opens one client per account) opens the run in the first and
closes it in the last.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..domain.states import SyncRunStatus
from ..infra.db import utcnow
from ..infra.models import SyncRun


def start(
    session: Session,
    *,
    kind: str,
    target_type: str = "",
    target_id: str | None = None,
    task_id: int | None = None,
) -> SyncRun:
    """Open a run in ``running``. The caller commits; ``finish`` closes it later."""
    run = SyncRun(
        kind=kind,
        target_type=target_type,
        target_id=str(target_id) if target_id is not None else None,
        status=SyncRunStatus.RUNNING,
        task_id=task_id,
    )
    session.add(run)
    session.flush()
    return run


def finish(
    session: Session,
    run_id: int,
    *,
    status: SyncRunStatus = SyncRunStatus.COMPLETED,
    discovered: int = 0,
    processed: int = 0,
    updated: int = 0,
    skipped: int = 0,
    failed: int = 0,
    error: str | None = None,
    next_run_at: datetime | None = None,
) -> SyncRun | None:
    """Close a run with its counts and duration. Idempotent enough to call once."""
    run = session.get(SyncRun, run_id)
    if run is None:  # pragma: no cover - the caller always holds a real id
        return None
    now = utcnow()
    run.status = status
    run.discovered = discovered
    run.processed = processed
    run.updated = updated
    run.skipped = skipped
    run.failed = failed
    run.error = (error or "").strip()[:500] or None
    run.finished_at = now
    run.next_run_at = next_run_at
    started = run.started_at or now
    run.duration_ms = max(0, int((now - started).total_seconds() * 1000))
    return run


def latest(
    session: Session, *, target_type: str, target_id: str, kind: str | None = None
) -> SyncRun | None:
    stmt = select(SyncRun).where(
        SyncRun.target_type == target_type, SyncRun.target_id == str(target_id)
    )
    if kind is not None:
        stmt = stmt.where(SyncRun.kind == kind)
    return session.scalar(stmt.order_by(SyncRun.started_at.desc(), SyncRun.id.desc()).limit(1))


def page(
    session: Session,
    *,
    target_type: str,
    target_id: str,
    kinds: Sequence[str] | None = None,
    exclude_kinds: Sequence[str] | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[SyncRun], int]:
    """The run history for one target, newest first — what the Sync history tab pages.

    ``kinds`` keeps only those; ``exclude_kinds`` drops them. One connected account had 160
    runs of which 122 were the price cron, so the two health checks and four scans that say
    whether *this account* is well sat thirteen pages down.
    """
    base = select(SyncRun).where(
        SyncRun.target_type == target_type, SyncRun.target_id == str(target_id)
    )
    if kinds:
        base = base.where(SyncRun.kind.in_(list(kinds)))
    if exclude_kinds:
        base = base.where(SyncRun.kind.not_in(list(exclude_kinds)))
    total = session.scalar(select(func.count()).select_from(base.order_by(None).subquery())) or 0
    page = max(1, page)
    page_size = max(1, min(page_size, 200))
    rows = session.scalars(
        base.order_by(SyncRun.started_at.desc(), SyncRun.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return list(rows), total


def prune(session: Session, *, keep_days: int) -> int:
    """Drop runs older than the retention window. Called by the daily purge job."""
    cutoff = utcnow() - timedelta(days=keep_days)
    result = session.execute(delete(SyncRun).where(SyncRun.started_at < cutoff))
    return int(result.rowcount or 0)
