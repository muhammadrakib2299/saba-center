"""Cleanup & Permanent Archive API routes.

Provides endpoints to:
- Run or dry-run 7-day automated cleanup of sold, confirmed-paid accounts.
- Inspect cleanup jobs, metrics, and per-account decision logs.
- Retrieve permanent historical archive records for research.
- Restore account folders from the archive database.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...domain.errors import NotFoundError
from ...infra.models import AccountArchive, CleanupJob, CleanupLog
from ...services import archive as archive_service
from ...services import cleanup as cleanup_service
from ...services import device_permissions
from ..deps import db_session, require_operator, require_permission

router = APIRouter(tags=["cleanup"])


class CleanupRunIn(BaseModel):
    dry_run: bool = Field(
        default=True,
        description="When true, simulates cleanup without deleting files or modifying disk.",
    )
    cooldown_days: int = Field(
        default=7, ge=1, le=365, description="Retention cooldown in days since verified payment."
    )
    target_phones: list[str] | None = Field(
        default=None, description="Optional specific list of phone numbers to evaluate."
    )


class CleanupRunOut(BaseModel):
    job_id: int
    job_type: str
    dry_run: bool
    started_at: str
    finished_at: str | None
    accounts_scanned: int
    accounts_eligible: int
    accounts_cleaned: int
    accounts_skipped: int
    accounts_failed: int
    reclaimed_bytes: int


class CleanupJobOut(BaseModel):
    id: int
    job_type: str
    dry_run: bool
    started_at: str
    finished_at: str | None
    accounts_scanned: int
    accounts_eligible: int
    accounts_cleaned: int
    accounts_skipped: int
    accounts_failed: int
    reclaimed_bytes: int
    error_summary: str | None


class CleanupLogOut(BaseModel):
    id: int
    job_id: int
    phone: str
    decision: str
    reason: str
    sale_id: int | None
    sold_at: str | None
    payment_verified_at: str | None
    archive_verified: bool
    files_removed: list[str]
    created_at: str


class ArchiveFileOut(BaseModel):
    id: int
    filename: str
    file_size_bytes: int
    sha256_checksum: str
    is_encrypted: bool
    archived_at: str


class AccountArchiveOut(BaseModel):
    id: int
    phone: str
    telegram_user_id: int | None
    country_iso: str | None
    dial_code: str | None
    country_source: str | None
    first_name: str
    last_name: str
    username: str
    reg_provider: str | None
    reg_outcome: str | None
    register_time: str | None
    device_fingerprint: dict[str, Any]
    sidecar_metadata: dict[str, Any]
    cost_cents: int | None
    currency: str
    import_id: int | None
    import_source_path: str | None
    imported_at: str | None
    import_history: list[dict[str, Any]]
    lifecycle_history: list[dict[str, Any]]
    diagnostics: dict[str, Any]
    sale_id: int | None
    buyer_id: int | None
    buyer_name: str | None
    price_cents: int | None
    quoted_price_cents: int | None
    price_source: str | None
    raw_price_line: str | None
    sold_at: str | None
    payment_verified_at: str | None
    sale_adjustments_cents: int
    net_proceeds_cents: int | None
    offers_summary: list[dict[str, Any]]
    cleanup_status: str
    folder_cleaned_at: str | None
    cleanup_job_id: int | None
    created_at: str
    updated_at: str
    files: list[ArchiveFileOut]


@router.post(
    "/cleanup/run",
    response_model=CleanupRunOut,
    dependencies=[Depends(require_permission("settings.manage"))],
)
def run_cleanup(
    body: CleanupRunIn,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> CleanupRunOut:
    """Run or preview the 7-day cleanup system. Defaults to dry-run simulation."""
    # Previewing is a read; actually removing working files needs the delete capability and the
    # operator's standing approval for destructive actions.
    if not body.dry_run:
        device_permissions.require_capability("File Delete")
        device_permissions.require_capability("Privileged Operation Approval")
    job = cleanup_service.run_cleanup_job(
        session,
        dry_run=body.dry_run,
        actor=actor,
        job_type="manual_dry_run" if body.dry_run else "manual_execute",
        cooldown_days=body.cooldown_days,
        target_phones=body.target_phones,
    )
    return CleanupRunOut(
        job_id=job.id,
        job_type=job.job_type,
        dry_run=job.dry_run,
        started_at=job.started_at.isoformat(),
        finished_at=job.finished_at.isoformat() if job.finished_at else None,
        accounts_scanned=job.accounts_scanned,
        accounts_eligible=job.accounts_eligible,
        accounts_cleaned=job.accounts_cleaned,
        accounts_skipped=job.accounts_skipped,
        accounts_failed=job.accounts_failed,
        reclaimed_bytes=job.reclaimed_bytes,
    )


@router.get(
    "/cleanup/jobs",
    response_model=list[CleanupJobOut],
    dependencies=[Depends(require_operator)],
)
def list_cleanup_jobs(
    limit: int = 20,
    session: Session = Depends(db_session),
) -> list[CleanupJobOut]:
    """List recent cleanup jobs with scan outcomes and reclaimed byte totals."""
    jobs = session.scalars(select(CleanupJob).order_by(CleanupJob.id.desc()).limit(limit)).all()
    return [
        CleanupJobOut(
            id=j.id,
            job_type=j.job_type,
            dry_run=j.dry_run,
            started_at=j.started_at.isoformat(),
            finished_at=j.finished_at.isoformat() if j.finished_at else None,
            accounts_scanned=j.accounts_scanned,
            accounts_eligible=j.accounts_eligible,
            accounts_cleaned=j.accounts_cleaned,
            accounts_skipped=j.accounts_skipped,
            accounts_failed=j.accounts_failed,
            reclaimed_bytes=j.reclaimed_bytes,
            error_summary=j.error_summary,
        )
        for j in jobs
    ]


@router.get(
    "/cleanup/jobs/{job_id}/logs",
    response_model=list[CleanupLogOut],
    dependencies=[Depends(require_operator)],
)
def get_cleanup_job_logs(
    job_id: int,
    session: Session = Depends(db_session),
) -> list[CleanupLogOut]:
    """Retrieve item-level audit decisions for one cleanup job."""
    device_permissions.require_capability("Audit Log Access")
    logs = session.scalars(
        select(CleanupLog).where(CleanupLog.job_id == job_id).order_by(CleanupLog.id)
    ).all()
    return [
        CleanupLogOut(
            id=log_entry.id,
            job_id=log_entry.job_id,
            phone=log_entry.phone,
            decision=log_entry.decision,
            reason=log_entry.reason,
            sale_id=log_entry.sale_id,
            sold_at=log_entry.sold_at.isoformat() if log_entry.sold_at else None,
            payment_verified_at=log_entry.payment_verified_at.isoformat()
            if log_entry.payment_verified_at
            else None,
            archive_verified=log_entry.archive_verified,
            files_removed=log_entry.files_removed or [],
            created_at=log_entry.created_at.isoformat(),
        )
        for log_entry in logs
    ]


@router.get(
    "/archive/{phone}",
    response_model=AccountArchiveOut,
    dependencies=[Depends(require_operator)],
)
def get_account_archive(
    phone: str,
    session: Session = Depends(db_session),
) -> AccountArchiveOut:
    """Retrieve full permanent historical archive for one phone number."""
    archive = session.scalar(select(AccountArchive).where(AccountArchive.phone == phone))
    if archive is None:
        raise NotFoundError(f"No permanent archive record found for {phone}.")

    return AccountArchiveOut(
        id=archive.id,
        phone=archive.phone,
        telegram_user_id=archive.telegram_user_id,
        country_iso=archive.country_iso,
        dial_code=archive.dial_code,
        country_source=archive.country_source,
        first_name=archive.first_name,
        last_name=archive.last_name,
        username=archive.username,
        reg_provider=archive.reg_provider,
        reg_outcome=archive.reg_outcome,
        register_time=archive.register_time.isoformat() if archive.register_time else None,
        device_fingerprint=archive.device_fingerprint or {},
        sidecar_metadata=archive.sidecar_metadata or {},
        cost_cents=archive.cost_cents,
        currency=archive.currency,
        import_id=archive.import_id,
        import_source_path=archive.import_source_path,
        imported_at=archive.imported_at.isoformat() if archive.imported_at else None,
        import_history=archive.import_history or [],
        lifecycle_history=archive.lifecycle_history or [],
        diagnostics=archive.diagnostics or {},
        sale_id=archive.sale_id,
        buyer_id=archive.buyer_id,
        buyer_name=archive.buyer_name,
        price_cents=archive.price_cents,
        quoted_price_cents=archive.quoted_price_cents,
        price_source=archive.price_source,
        raw_price_line=archive.raw_price_line,
        sold_at=archive.sold_at.isoformat() if archive.sold_at else None,
        payment_verified_at=archive.payment_verified_at.isoformat()
        if archive.payment_verified_at
        else None,
        sale_adjustments_cents=archive.sale_adjustments_cents,
        net_proceeds_cents=archive.net_proceeds_cents,
        offers_summary=archive.offers_summary or [],
        cleanup_status=archive.cleanup_status,
        folder_cleaned_at=archive.folder_cleaned_at.isoformat()
        if archive.folder_cleaned_at
        else None,
        cleanup_job_id=archive.cleanup_job_id,
        created_at=archive.created_at.isoformat(),
        updated_at=archive.updated_at.isoformat(),
        files=[
            ArchiveFileOut(
                id=af.id,
                filename=af.filename,
                file_size_bytes=af.file_size_bytes,
                sha256_checksum=af.sha256_checksum,
                is_encrypted=af.is_encrypted,
                archived_at=af.archived_at.isoformat(),
            )
            for af in archive.files
        ],
    )


@router.post(
    "/archive/{phone}/restore",
    dependencies=[Depends(require_permission("settings.manage"))],
)
def restore_account_archive(
    phone: str,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> dict[str, Any]:
    """Reconstitute an account folder on disk from its permanent archive."""
    try:
        return archive_service.restore_account(session, phone)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
