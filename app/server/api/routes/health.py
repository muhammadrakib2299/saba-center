"""Health: one endpoint the dashboard panel reads.

A silently dead job or a locked vault should be visible as a value, not as an absence.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ... import __version__
from ...config import get_settings
from ...domain.states import Availability, TaskState
from ...infra.models import Account, Task
from ...infra.secrets import secret_box
from ...services import app_settings
from ...services.importing import open_quarantine_count
from ..deps import db_session, require_operator
from ..schemas import (
    BackupFileOut,
    HealthOut,
    JobStatusOut,
    LaneOut,
    LanesOut,
    SellerCapacityOut,
)

router = APIRouter(tags=["ops"])


@router.get("/jobs", response_model=list[JobStatusOut])
def job_status(
    session: Session = Depends(db_session), _: str = Depends(require_operator)
) -> list[JobStatusOut]:
    """A silently dead job shows here as an ageing timestamp, not as an absence."""
    from ... import jobs

    return [JobStatusOut(**row) for row in jobs.status(session)]


@router.get("/lanes", response_model=LanesOut)
def lanes_status(
    session: Session = Depends(db_session), _: str = Depends(require_operator)
) -> LanesOut:
    """What is running, what is waiting, and what is holding each lane back (**D74**).

    One request for the whole panel rather than one per lane — the same rule the runs board
    keeps (**D54**), and for the same reason: seven cards polling seven endpoints to draw one
    line each is seven times the work to answer one question.

    Read off the ``tasks`` table, so it is true after a restart and true about a worker
    running in another process. ``worker_running`` is the one thing that cannot be: a lane
    with eighty queued and a dead worker looks exactly like a lane that is merely busy, and
    those need opposite reactions.
    """
    from ...main import worker_is_running
    from ...services import balancer

    return LanesOut(
        lanes=[LaneOut(**row) for row in balancer.lane_status(session)],
        sellers=SellerCapacityOut(**balancer.seller_capacity(session)),
        worker_running=worker_is_running(),
    )


@router.get("/health", response_model=HealthOut)
def health(session: Session = Depends(db_session)) -> HealthOut:
    settings = get_settings()
    from ...main import worker_is_running  # late import: avoids a cycle at import time

    return HealthOut(
        status="ok",
        version=__version__,
        safe_mode=app_settings.safe_mode(),
        vault_unlocked=secret_box.unlocked,
        data_dir=str(settings.data_dir),
        accounts=session.scalar(select(func.count(Account.id)).where(Account.deleted_at.is_(None)))
        or 0,
        # Live stock, which is what the rail badge means by a number.
        sellable=session.scalar(
            select(func.count(Account.id)).where(
                Account.deleted_at.is_(None), Account.availability == Availability.SELLABLE
            )
        )
        or 0,
        # Numbers, not files. This badges the sidebar and the dashboard, and a refused pair
        # puts two rows in quarantine — so eleven dead accounts read as 22.
        open_quarantine=open_quarantine_count(session),
        pending_tasks=session.scalar(
            select(func.count(Task.id)).where(Task.state.in_([TaskState.PENDING, TaskState.LEASED]))
        )
        or 0,
        worker_running=worker_is_running(),
        telegram_fake=settings.telegram_fake,
        **_diagnostics(session),
    )


def _diagnostics(session: Session) -> dict:
    """The facts the Settings page's Diagnostics card shows (**D61**). Each guarded: a
    diagnostic that cannot be read is a blank, never a failed health check."""
    import shutil
    from datetime import UTC

    from ... import jobs
    from ...schema import current_revision

    settings = get_settings()
    out: dict = {}
    try:
        out["worker_heartbeat_at"] = jobs.last_heartbeat(session)
    except Exception:  # pragma: no cover
        out["worker_heartbeat_at"] = None
    try:
        out["schema_revision"] = current_revision()
    except Exception:  # pragma: no cover
        out["schema_revision"] = None
    try:
        size = settings.db_path.stat().st_size if settings.db_path.exists() else 0
        wal = settings.db_path.with_name(settings.db_path.name + "-wal")
        if wal.exists():
            size += wal.stat().st_size
        out["db_size_bytes"] = int(size)
    except Exception:  # pragma: no cover
        out["db_size_bytes"] = 0
    try:
        out["disk_free_bytes"] = int(shutil.disk_usage(settings.data_dir).free)
    except Exception:  # pragma: no cover
        out["disk_free_bytes"] = 0
    files = list_backups()
    out["backups_count"] = len(files)
    out["last_backup_at"] = files[0].at if files else None
    if out["last_backup_at"] is not None and out["last_backup_at"].tzinfo is None:
        out["last_backup_at"] = out["last_backup_at"].replace(tzinfo=UTC)
    return out


def list_backups() -> list[BackupFileOut]:
    """Every encrypted backup on disk, newest first. Names and sizes; never a byte of them."""
    from datetime import UTC, datetime

    from ...services.backup import SUFFIX

    settings = get_settings()
    directory = settings.backups_dir
    if not directory.is_dir():
        return []
    rows: list[BackupFileOut] = []
    for path in directory.iterdir():
        if not path.is_file() or not path.name.endswith(SUFFIX):
            continue
        stat = path.stat()
        rows.append(
            BackupFileOut(
                name=path.name,
                kind="database" if path.name.startswith("app-") else "vault",
                bytes=int(stat.st_size),
                at=datetime.fromtimestamp(stat.st_mtime, tz=UTC),
            )
        )
    rows.sort(key=lambda row: row.at, reverse=True)
    return rows


@router.get("/backups", response_model=list[BackupFileOut])
def backups(_: str = Depends(require_operator)) -> list[BackupFileOut]:
    """What is in ``data/backups``, newest first — so "is there a copy" has a date and a
    size, not a directory to open. Restoring is a command (OPERATIONS §5), not a button."""
    return list_backups()
