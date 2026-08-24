"""Operations: proxies, jobs, reports, audit, backup.

Everything here answers a question the operator asks between runs — is anything degraded,
is the money real, when did that account change, and is there a backup.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...infra.models import AuditEvent
from ...services import proxies, reporting
from ...worker import enqueue
from ..deps import db_session, require_operator
from ..schemas import ProxyHealthOut, TaskOut

router = APIRouter(tags=["ops"])


@router.get("/proxies", response_model=list[ProxyHealthOut])
def list_proxies(
    session: Session = Depends(db_session), _: str = Depends(require_operator)
) -> list[ProxyHealthOut]:
    """Host and port only. The credentials exist; they are never displayed."""
    return [ProxyHealthOut(**row) for row in proxies.summary(session)]


@router.post("/proxies/check", response_model=list[ProxyHealthOut])
def check_proxies(
    session: Session = Depends(db_session), _: str = Depends(require_operator)
) -> list[ProxyHealthOut]:
    proxies.check_all(session)
    session.flush()
    return [ProxyHealthOut(**row) for row in proxies.summary(session)]


@router.get("/reports/dashboard", response_model=dict)
def dashboard(session: Session = Depends(db_session), _: str = Depends(require_operator)) -> dict:
    return reporting.dashboard(session)


@router.get("/reports/decay", response_model=dict)
def decay(
    days: int = 30,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> dict:
    """How fast stock rots. The one metric that changes what is worth buying."""
    return reporting.decay(session, days=days)


@router.get("/reports/otp", response_model=list[dict])
def otp(session: Session = Depends(db_session), _: str = Depends(require_operator)) -> list[dict]:
    return reporting.otp_success(session)


@router.get("/audit", response_model=list[dict])
def audit_log(
    entity: str | None = None,
    action: str | None = None,
    limit: int = 100,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> list[dict]:
    """Why was this account signed out, which reply caused it, and who launched the run."""
    stmt = select(AuditEvent).order_by(AuditEvent.at.desc()).limit(min(limit, 500))
    if entity:
        stmt = stmt.where(AuditEvent.entity_type == entity)
    if action:
        stmt = stmt.where(AuditEvent.action.like(f"{action}%"))
    return [
        {
            "id": event.id,
            "at": event.at,
            "actor": event.actor,
            "action": event.action,
            "entity_type": event.entity_type,
            "entity_id": event.entity_id,
            "run_id": event.run_id,
            "before": event.before,
            "after": event.after,
            "note": event.note,
        }
        for event in session.scalars(stmt)
    ]


@router.post("/backup", response_model=TaskOut, status_code=202)
def run_backup(
    session: Session = Depends(db_session), _: str = Depends(require_operator)
) -> TaskOut:
    """Encrypt or move the result off this machine — it is a full credential copy."""
    return TaskOut.model_validate(enqueue(session, "backup", {}))
