"""Health: one endpoint the dashboard panel reads.

A silently dead job or a locked vault should be visible as a value, not as an absence.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ... import __version__
from ...config import get_settings
from ...domain.errors import ConflictError
from ...domain.states import Availability, TaskState
from ...infra.db import pool_status, utcnow
from ...infra.logging import get_logger
from ...infra.models import Account, Task
from ...infra.secrets import secret_box
from ...services import app_settings, importing
from ...services.importing import open_quarantine_count
from ..deps import SESSION_COOKIE, db_session, is_public, pc_only, require_operator
from ..schemas import (
    BackupFileOut,
    HealthOut,
    JobStatusOut,
    LaneOut,
    LanesOut,
    LogFolderOut,
    SellerCapacityOut,
    StateOut,
)

log = get_logger("health")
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
def health(request: Request, session: Session = Depends(db_session)) -> HealthOut | JSONResponse:
    settings = get_settings()
    from ... import jobs
    from ...main import worker_is_running  # late import: avoids a cycle at import time
    from ...services import auth, work_report
    from ...services.backup import folder as backup_folder

    diagnostics = _diagnostics(session)
    running = worker_is_running()
    try:
        failing_jobs = jobs.failing(session)
    except Exception:  # pragma: no cover - a diagnostic that cannot be read is a blank
        failing_jobs = []
    # What is wrong right now, if anything (review W6). `status` was the constant "ok" —
    # beside a worker that had stopped claiming, and a disk with nothing left on it.
    problems = work_report.health_problems(
        worker_expected=settings.worker_enabled,
        worker_running=running,
        stall_reason=str(diagnostics.get("worker_stall_reason") or ""),
        disk_free_bytes=int(diagnostics.get("disk_free_bytes") or 0),
        failing_jobs=failing_jobs,
    )
    if is_public(request) and (
        auth.principal_for(request.cookies.get(SESSION_COOKIE), session, slide=False) is None
    ):
        # This route asks nobody who they are, because the launcher and the sign-in screen
        # read it before anybody is. On a PC only the PC could. At a public address a stranger
        # can, and the counts below — stock, quarantine, where the data is kept — are not
        # theirs (**D125**). They are told whether the app is up, which a monitor needs.
        return JSONResponse({"status": "degraded" if problems else "ok"})
    return HealthOut(
        status="degraded" if problems else "ok",
        problems=problems,
        version=__version__,
        safe_mode=app_settings.safe_mode(),
        vault_unlocked=secret_box.unlocked,
        data_dir=str(settings.data_dir),
        backups_dir=str(backup_folder()),
        logs_dir=str(settings.logs_dir),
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
        worker_running=running,
        telegram_fake=settings.telegram_fake,
        **diagnostics,
    )


@router.post(
    "/system/logs/open-folder",
    response_model=LogFolderOut,
    # Explorer is a PC's; on the copy on a server there is no desktop to show it on (V2b).
    dependencies=[Depends(pc_only("Showing a folder"))],
)
def open_log_folder(actor: str = Depends(require_operator)) -> LogFolderOut:
    """Show the app's log folder in this machine's file manager, with ``app.jsonl`` chosen.

    What support asks for when something went wrong, and it was on no screen: a person had to
    know ``%LOCALAPPDATA%\\TG Sell Automations\\data\\logs`` by heart (install review, startup
    A8). Diagnostics shows the folder, and this opens it.

    **No path is taken from the request**: it is the app's own log folder, the same argument
    ``/imports/{id}/open-folder`` makes. A POST, because it does something, and a person's.

    **A folder that cannot be shown is a sentence**, ``logs.folder_not_shown``, with Windows'
    reason and the path to open by hand, which the toast shows. It was an unhandled 500, and the
    answer's ``opened`` was true whenever there was an answer at all, so it said nothing and has
    gone (install review, second pass).
    """
    folder = get_settings().logs_dir
    try:
        folder.mkdir(parents=True, exist_ok=True)
        log_file = folder / "app.jsonl"
        importing.reveal_in_file_manager(log_file if log_file.exists() else folder)
    except OSError as exc:
        raise ConflictError(
            f"The log folder could not be shown ({exc.strerror or exc}). It is at {folder}.",
            code="logs.folder_not_shown",
            details={"path": str(folder)},
        ) from exc
    log.info("logs.folder_opened", actor=actor)
    return LogFolderOut(path=str(folder))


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
        from ...worker import claim_stall

        out["worker_stall_reason"] = claim_stall()
    except Exception:  # pragma: no cover
        out["worker_stall_reason"] = ""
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
    # The encrypted artefacts only: a key file is what opens a backup, not one more of them.
    files = [row for row in list_backups() if row.kind != "key"]
    out["backups_count"] = len(files)
    out["last_backup_at"] = files[0].at if files else None
    if out["last_backup_at"] is not None and out["last_backup_at"].tzinfo is None:
        out["last_backup_at"] = out["last_backup_at"].replace(tzinfo=UTC)
    return out


def list_backups() -> list[BackupFileOut]:
    """Every file of every backup set on disk, newest first. Names and sizes; never a byte.

    The key file is listed with the two encrypted artefacts it opens (**W1**): whether a copy
    can be opened without this machine's database is the question the panel exists to answer,
    and the key file being there is the answer. A folder that cannot be read — the second
    disk, unplugged — is an empty list here and a notice on the bell.
    """
    from datetime import UTC, datetime

    from ...services.backup import folder, kind_of

    rows: list[BackupFileOut] = []
    try:
        for path in folder().iterdir():
            kind = kind_of(path) if path.is_file() else None
            if kind is None:
                continue
            stat = path.stat()
            rows.append(
                BackupFileOut(
                    name=path.name,
                    kind=kind,
                    bytes=int(stat.st_size),
                    at=datetime.fromtimestamp(stat.st_mtime, tz=UTC),
                )
            )
    except OSError:
        return []
    rows.sort(key=lambda row: row.at, reverse=True)
    return rows


@router.get("/backups", response_model=list[BackupFileOut])
def backups(_: str = Depends(require_operator)) -> list[BackupFileOut]:
    """What is in the backup folder, newest first — so "is there a copy" has a date and a
    size, not a directory to open. Restoring is a command (OPERATIONS §5), not a button."""
    return list_backups()


#: The version of the snapshot's shape. Adding a key does not change it; removing one, or
#: changing what one means, does (`StateOut`).
STATE_SCHEMA_VERSION = 1


@router.get("/state", response_model=StateOut)
def system_state(
    session: Session = Depends(db_session), _: str = Depends(require_operator)
) -> dict:
    """**One machine-readable snapshot of everything that matters** (§228).

    `/health`, `/jobs`, `/lanes`, `/accounts/stats` and `/runs` each answer a slice, and a
    caller that wants to know *how is this installation doing* has to make five calls and join
    them. That is a nuisance for a person and a real obstacle for a program: an agent's first
    act, every time, would be five requests and a reconciliation of five shapes.

    So this is the join, done once, server-side, in the vocabulary the rest of the API already
    uses. It was deliberately a plain dict, so that a new lane or fate needed one edit and not
    two. It has a response model now (`StateOut`, review §7 item 1) because a program reads
    the schema before it reads the answer — and the open-ended parts are still plain maps, so
    a new lane, fate or table still needs no second edit. A new *key* does, and a test holds
    the two files together: a model drops what it does not declare without a word.

    It carries its own ``schema_version``, the bell's notices, and how long the oldest due
    work has waited — the one number that tells a moving queue from a stuck one.

    **Read-only, and cheap.** Counts are grouped queries, not per-row work, and the consistency
    section reuses :func:`services.consistency.check` — which reads and never writes, unlike the
    nightly ``sweep`` beside it that may queue a verification.
    """
    from ... import worker as worker_module
    from ...domain.states import AccountDisposition, RunState
    from ...infra.models import Offer, Sale, SellRun
    from ...lanes import LANES
    from ...main import worker_is_running
    from ...services import consistency, ledger, selling, work_report

    settings = get_settings()

    def grouped(column) -> dict[str, int]:
        return {
            str(value): count
            for value, count in session.execute(
                select(column, func.count(Account.id))
                .where(Account.deleted_at.is_(None))
                .group_by(column)
            )
            if value is not None
        }

    tasks_by_state = {
        str(state): count
        for state, count in session.execute(
            select(Task.state, func.count(Task.id)).group_by(Task.state)
        )
    }

    live_runs = session.scalars(
        select(SellRun).where(SellRun.state.in_(list(selling.LIVE_RUN_STATES)))
    ).all()

    # The folder's own listing, newest first. Its date is `at` — this read `.taken_at`, a
    # field the row has never had, so the route answered 500 from the first backup on, which
    # is every installation a day old (review W3). And a backup is a *set*: a database copy,
    # the vault's, and since **D100** the key file that opens them. Counting the files made
    # one backup read as three.
    #
    # Dates leave in the form every other route sends (`iso_utc`: milliseconds and `Z`). A
    # plain `.isoformat()` here made the same backup's date read differently on `/backups`
    # and on this route, and a program that joins the two is comparing strings.
    from ...infra.telegram.gateway import iso_utc

    backups = list_backups()
    newest_backup = iso_utc(backups[0].at) if backups else None
    backup_sets = sum(1 for row in backups if row.kind == "database")

    from ...services import notifications

    # The oldest work that is due and not yet started. Not `created_at`: a retry that is
    # backing off, or a job set for the hour, is on time, and counting it would make a
    # healthy queue look stuck.
    now = utcnow()
    oldest_due = session.scalar(
        select(func.min(Task.next_run_at)).where(
            Task.state == TaskState.PENDING, Task.next_run_at <= now
        )
    )
    oldest_queued_seconds = (
        max(0, int((now - oldest_due).total_seconds())) if oldest_due is not None else None
    )

    return {
        "schema_version": STATE_SCHEMA_VERSION,
        "version": __version__,
        # What is asking for a person, worst first: the bell's own list, so a program reads
        # what a person would and nothing is decided twice.
        "notices": [
            {
                "key": notice["key"],
                "severity": notice["severity"],
                "title": notice["title"],
                "detail": notice["detail"],
                "to": notice["to"],
                "count": int(notice.get("count") or 0),
                "kind": notice.get("kind") or "state",
            }
            for notice in notifications.collect(session)
        ],
        # What the app will and will not do right now, before any number below is read.
        "posture": {
            "vault_unlocked": secret_box.unlocked,
            "safe_mode": app_settings.safe_mode(),
            "worker_running": worker_is_running(),
            "telegram_fake": settings.telegram_fake,
            "automation": {
                "clear_cloud_passwords": bool(
                    app_settings.value("clear_cloud_passwords_automatically")
                ),
                "sign_out_others_before_handover": bool(
                    app_settings.value("sole_possession_before_handover")
                ),
                "sign_out_others_during_runs": bool(
                    app_settings.value("sign_out_other_devices_during_runs")
                ),
                "offer_shared_accounts": bool(app_settings.value("offer_shared_accounts")),
            },
        },
        "stock": {
            "total": session.scalar(
                select(func.count(Account.id)).where(Account.deleted_at.is_(None))
            )
            or 0,
            "by_availability": grouped(Account.availability),
            "by_disposition": grouped(Account.disposition),
            # The one number that answers "can anything be sold today".
            "sellable": grouped(Account.availability).get(str(Availability.SELLABLE), 0),
            "waiting_2fa": session.scalar(
                select(func.count(Account.id)).where(
                    Account.deleted_at.is_(None),
                    Account.disposition == AccountDisposition.WAITING,
                    Account.waiting_kind == "twofa_reset",
                )
            )
            or 0,
            "open_quarantine": open_quarantine_count(session),
        },
        "ledger": {
            "sales": session.scalar(select(func.count(Sale.id))) or 0,
            "cents": session.scalar(select(func.coalesce(func.sum(ledger.net_sql()), 0))) or 0,
            "verified": session.scalar(
                select(func.count(Sale.id)).where(Sale.verified_at.is_not(None))
            )
            or 0,
            "refused": session.scalar(
                select(func.count(Sale.id)).where(Sale.rejected_at.is_not(None))
            )
            or 0,
            "pending": session.scalar(
                select(func.count(Sale.id)).where(
                    Sale.verified_at.is_(None), Sale.rejected_at.is_(None)
                )
            )
            or 0,
            "open_offers": session.scalar(
                select(func.count(Offer.id)).where(Offer.settled_at.is_(None))
            )
            or 0,
        },
        "work": {
            "tasks_by_state": tasks_by_state,
            "dead": tasks_by_state.get(str(TaskState.DEAD), 0),
            "oldest_queued_seconds": oldest_queued_seconds,
            "lanes": [{"name": lane.name, "width": lane.width} for lane in LANES],
            # How full the database's connection pool is and has been (review W7). A
            # `most_in_use` near `limit` is the lanes asking for more than there is.
            "db_pool": pool_status(),
            # Per kind, for the last day: how many ran, how long they took, and the longest
            # any waited to start (review W6). Slowest first.
            "timing": work_report.task_timing(session),
            "runs_live": [
                {"id": run.id, "state": str(run.state), "started_at": iso_utc(run.started_at)}
                for run in live_runs
            ],
            "runs_total": session.scalar(select(func.count(SellRun.id))) or 0,
            "runs_failed": session.scalar(
                select(func.count(SellRun.id)).where(SellRun.state == RunState.FAILED)
            )
            or 0,
        },
        # Where this installation is *wrong about itself*, if anywhere. The most useful thing
        # in the document for a person or a program deciding what to do next.
        "consistency": [
            {"key": f.key, "label": f.label, "count": f.count, "fix": f.fix, "money": f.money}
            for f in consistency.check(session)
        ],
        # How big the tables that grow have become, and which of them a daily job trims
        # (review W5). The others are the record, kept until the operator decides.
        "size": {
            "db_bytes": int(_diagnostics(session).get("db_size_bytes") or 0),
            "rows": work_report.table_rows(session),
            "trimmed_daily": sorted(work_report.TRIMMED_DAILY),
            "finished_tasks_kept_days": worker_module.KEEP_FINISHED_TASKS_DAYS,
        },
        "durability": {
            "backups": backup_sets,
            "backup_files": len(backups),
            "newest_backup_at": newest_backup,
            "interval_seconds": int(app_settings.value("backup_interval_seconds")),
            "keep": int(app_settings.value("backup_keep")),
        },
    }
