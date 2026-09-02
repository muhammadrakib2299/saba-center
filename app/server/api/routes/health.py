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
from ..schemas import HealthOut, JobStatusOut

router = APIRouter(tags=["ops"])


@router.get("/jobs", response_model=list[JobStatusOut])
def job_status(
    session: Session = Depends(db_session), _: str = Depends(require_operator)
) -> list[JobStatusOut]:
    """A silently dead job shows here as an ageing timestamp, not as an absence."""
    from ... import jobs

    return [JobStatusOut(**row) for row in jobs.status(session)]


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
    )
