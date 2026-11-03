"""Automated 7-Day Cleanup Service for Sold and Confirmed-Paid Accounts.

Safely removes eligible account folders from data/vault/accounts/<phone> after:
1. Positively verifying that the account was sold.
2. Positively verifying that payment is confirmed received (Sale.verified_at IS NOT NULL,
   Sale.rejected_at IS NULL, Sale.blocked_at IS NULL).
3. Ensuring the 7-day retention cooldown has elapsed since sale and verification.
4. Committing and cryptographically verifying the permanent archive database records.
5. Recording auditable CleanupJob and CleanupLog decisions.
6. Supporting non-destructive dry-run previews.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import Settings, get_settings
from ..domain.errors import AppError, LockedError
from ..domain.states import Availability
from ..infra.db import utcnow
from ..infra.logging import get_logger
from ..infra.models import (
    Account,
    ArchiveFile,
    CleanupJob,
    CleanupLog,
    Sale,
)
from ..infra.vault import Vault, sha256_file
from . import archive as archive_service
from . import audit

log = get_logger("cleanup")


class CleanupError(AppError):
    code = "cleanup.error"
    http_status = 500
    title = "Cleanup Operation Error"


def evaluate_account_eligibility(
    session: Session,
    phone: str,
    *,
    cooldown_days: int = 7,
    now=None,
) -> tuple[bool, str, Sale | None]:
    """Determine whether an account folder is eligible for deletion.

    Returns (is_eligible, reason_code, sale_record).
    """
    now = now or utcnow()
    cutoff = now - timedelta(days=cooldown_days)

    account = session.scalar(select(Account).where(Account.phone == phone))
    if account is None:
        return False, "account_not_found", None

    if account.availability is not Availability.SOLD:
        return False, f"availability_not_sold:{account.availability.value}", None

    # Check Sale record
    sale = session.scalar(select(Sale).where(Sale.account_phone == phone).order_by(Sale.id.desc()))
    if sale is None:
        return False, "no_sale_record", None

    # Payment must be verified received
    if sale.verified_at is None:
        return False, "payment_unverified", sale

    # Must not be rejected or blocked
    if sale.rejected_at is not None:
        return False, "sale_rejected", sale

    if sale.blocked_at is not None:
        return False, "sale_blocked", sale

    # Cooldown check: both sold_at and verified_at must be older than the cooldown
    if sale.sold_at > cutoff:
        return False, f"sold_too_recently:sold_at_{sale.sold_at.isoformat()}", sale

    if sale.verified_at > cutoff:
        return False, f"verified_too_recently:verified_at_{sale.verified_at.isoformat()}", sale

    return True, "eligible_sold_and_paid", sale


def _files_not_preserved(session: Session, folder: Path, phone: str) -> list[str]:
    """Which files in ``folder`` the permanent archive does **not** hold a sealed copy of.

    Empty means every one of them is recoverable, so the folder may go. Anything in the list
    is a file that deleting would lose for ever.
    """
    missing: list[str] = []
    for path in sorted(folder.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(folder).as_posix()
        row = session.scalar(
            select(ArchiveFile).where(
                ArchiveFile.phone == phone,
                ArchiveFile.filename == rel,
            )
        )
        if (
            row is None
            or not row.is_encrypted
            or not row.encrypted_payload
            or row.sha256_checksum != sha256_file(path)
        ):
            missing.append(rel)
    return missing


def _removable_files(folder: Path) -> list[Path]:
    """What a cleanup takes away: every file in the folder but a ``.session``.

    Session files are kept for good, at the operator's word — a sold account is signed out at
    Telegram, and its file stays on disk.
    """
    return sorted(p for p in folder.rglob("*") if p.is_file() and not p.name.endswith(".session"))


def run_cleanup_job(
    session: Session,
    *,
    dry_run: bool = False,
    actor: str = "system",
    job_type: str = "scheduled_7day",
    cooldown_days: int = 7,
    target_phones: list[str] | None = None,
    settings: Settings | None = None,
) -> CleanupJob:
    """Execute or simulate a 7-day cleanup job across sold and confirmed accounts."""
    settings = settings or get_settings()
    vault = Vault(settings)
    now = utcnow()

    job = CleanupJob(
        job_type=job_type,
        dry_run=dry_run,
        started_at=now,
    )
    session.add(job)
    session.flush()

    # Find candidate phones
    if target_phones is not None:
        candidate_phones = list(target_phones)
    else:
        # Scan all accounts with availability == 'sold'
        candidate_phones = list(
            session.scalars(select(Account.phone).where(Account.availability == Availability.SOLD))
        )

    job.accounts_scanned = len(candidate_phones)

    for phone in candidate_phones:
        eligible, reason, sale = evaluate_account_eligibility(
            session, phone, cooldown_days=cooldown_days, now=now
        )
        folder = vault.account_dir(phone)
        folder_exists = folder.is_dir()

        if not eligible:
            job.accounts_skipped += 1
            log_item = CleanupLog(
                job_id=job.id,
                phone=phone,
                decision="skipped",
                reason=reason,
                sale_id=sale.id if sale else None,
                sold_at=sale.sold_at if sale else None,
                payment_verified_at=sale.verified_at if sale else None,
                archive_verified=False,
                files_removed=[],
                created_at=utcnow(),
            )
            session.add(log_item)
            continue

        # Account is eligible!
        job.accounts_eligible += 1

        removable = _removable_files(folder) if folder_exists else []
        if not removable:
            # Already deleted, missing — or cleaned before, with only its session files kept.
            # The folder outlives a cleanup now (the operator keeps every `.session`), so
            # "the folder is there" no longer means "not yet cleaned": without this, every
            # sweep re-archived every sold account ever and counted its session as reclaimed.
            job.accounts_cleaned += 1
            log_item = CleanupLog(
                job_id=job.id,
                phone=phone,
                decision="already_cleaned",
                reason=(
                    "eligible_sold_and_paid:only_sessions_kept"
                    if folder_exists
                    else "eligible_sold_and_paid:folder_already_absent"
                ),
                sale_id=sale.id if sale else None,
                sold_at=sale.sold_at if sale else None,
                payment_verified_at=sale.verified_at if sale else None,
                archive_verified=True,
                files_removed=[],
                created_at=utcnow(),
            )
            session.add(log_item)
            continue

        folder_bytes = sum(path.stat().st_size for path in removable)

        if dry_run:
            job.accounts_cleaned += 1
            job.reclaimed_bytes += folder_bytes
            files_to_remove = [path.relative_to(folder).as_posix() for path in removable]
            log_item = CleanupLog(
                job_id=job.id,
                phone=phone,
                decision="dry_run_eligible",
                reason=f"eligible_sold_and_paid:simulated_{folder_bytes}_bytes",
                sale_id=sale.id if sale else None,
                sold_at=sale.sold_at if sale else None,
                payment_verified_at=sale.verified_at if sale else None,
                archive_verified=False,
                files_removed=files_to_remove,
                created_at=utcnow(),
            )
            session.add(log_item)
            continue

        # LIVE EXECUTION:
        # Step 1: Pre-deletion permanent archival & hash verification
        try:
            archive = archive_service.archive_account(
                session, phone, settings=settings, cleanup_job_id=job.id
            )
        except LockedError:
            # Not this account's fault and not something to record against it: the vault is
            # shut for the whole job. Let it out so the worker defers the task and retries
            # once the passphrase is in, rather than marking every account failed and moving
            # the 7-day clock on as though the sweep had happened.
            job.finished_at = utcnow()
            session.flush()
            log.warning("cleanup.vault_locked", job_id=job.id, phone=phone)
            raise
        except Exception as exc:
            job.accounts_failed += 1
            log_item = CleanupLog(
                job_id=job.id,
                phone=phone,
                decision="failed_archival",
                reason=f"archival_error:{str(exc)[:500]}",
                sale_id=sale.id if sale else None,
                sold_at=sale.sold_at if sale else None,
                payment_verified_at=sale.verified_at if sale else None,
                archive_verified=False,
                files_removed=[],
                created_at=utcnow(),
            )
            session.add(log_item)
            log.error("cleanup.archival_failed", phone=phone, error=str(exc))
            continue

        # Step 2: Strict path security assertion
        resolved_folder = folder.resolve()
        expected_parent = settings.accounts_dir.resolve()
        if resolved_folder.parent != expected_parent or resolved_folder.name != phone:
            job.accounts_failed += 1
            log_item = CleanupLog(
                job_id=job.id,
                phone=phone,
                decision="failed_path_security",
                reason=f"path_security_violation:resolved_path_{resolved_folder}",
                sale_id=sale.id if sale else None,
                sold_at=sale.sold_at if sale else None,
                payment_verified_at=sale.verified_at if sale else None,
                archive_verified=True,
                files_removed=[],
                created_at=utcnow(),
            )
            session.add(log_item)
            log.error("cleanup.path_security_violation", phone=phone, path=str(resolved_folder))
            continue

        # Step 2b: Prove the archive holds every file about to be destroyed.
        #
        # `archive_account` verifies its own work, and this asks the same question again from
        # the other side, immediately before the irreversible step: every file still on disk
        # has a row, sealed, with a payload, under the checksum it has right now. The cost is
        # one query per file; what it buys is that no future change to the archive path can
        # turn this into a delete-without-a-copy.
        unpreserved = _files_not_preserved(session, folder, phone)
        if unpreserved:
            job.accounts_failed += 1
            log_item = CleanupLog(
                job_id=job.id,
                phone=phone,
                decision="failed_archive_incomplete",
                reason=f"archive_missing_files:{','.join(unpreserved)[:400]}",
                sale_id=sale.id if sale else None,
                sold_at=sale.sold_at if sale else None,
                payment_verified_at=sale.verified_at if sale else None,
                archive_verified=False,
                files_removed=[],
                created_at=utcnow(),
            )
            session.add(log_item)
            log.error("cleanup.archive_incomplete", phone=phone, missing=unpreserved)
            continue

        # Step 3: Clean up auxiliary files safely while preserving all .session files —
        # at any depth, so a session kept in a subfolder is not taken with the folder.
        files_removed = []
        try:
            for path in removable:
                path.unlink(missing_ok=True)
                files_removed.append(path.relative_to(folder).as_posix())
            for sub in sorted(
                (p for p in folder.rglob("*") if p.is_dir()),
                key=lambda p: len(p.parts),
                reverse=True,
            ):
                if not any(sub.iterdir()):
                    sub.rmdir()
        except OSError as exc:
            job.accounts_failed += 1
            log_item = CleanupLog(
                job_id=job.id,
                phone=phone,
                decision="failed_deletion",
                reason=f"filesystem_error:{str(exc)[:500]}",
                sale_id=sale.id if sale else None,
                sold_at=sale.sold_at if sale else None,
                payment_verified_at=sale.verified_at if sale else None,
                archive_verified=True,
                files_removed=[],
                created_at=utcnow(),
            )
            session.add(log_item)
            log.error("cleanup.deletion_failed", phone=phone, error=str(exc))
            continue

        # Step 4: Update archive status & audit
        archive.cleanup_status = "folder_deleted"
        archive.folder_cleaned_at = utcnow()

        # Clean up any lingering TG Lab portable profile for this sold account — unless its
        # Telegram is running (the folder is its live data; the next sweep gets it), and
        # counting only what actually went: `rmtree(ignore_errors=True)` leaves whatever is
        # locked behind, and the bytes summed before it over-reported what was reclaimed.
        try:
            import shutil

            from .softwares import portable_pids, portable_profile

            p_profile = portable_profile(phone)
            if p_profile.is_dir():
                if portable_pids(phone):
                    log.warning("cleanup.portable_profile_in_use", phone=phone)
                else:
                    before = sum(f.stat().st_size for f in p_profile.rglob("*") if f.is_file())
                    shutil.rmtree(p_profile, ignore_errors=True)
                    left = (
                        sum(f.stat().st_size for f in p_profile.rglob("*") if f.is_file())
                        if p_profile.exists()
                        else 0
                    )
                    folder_bytes += before - left
        except Exception:
            pass

        job.accounts_cleaned += 1
        job.reclaimed_bytes += folder_bytes

        audit.record(
            session,
            action="account.folder_cleaned",
            actor=actor,
            entity_type="account",
            entity_id=phone,
            note=f"sold folder removed after 7-day cooldown (sale #{sale.id if sale else None})",
            after={"reclaimed_bytes": folder_bytes, "files_removed": files_removed},
        )

        log_item = CleanupLog(
            job_id=job.id,
            phone=phone,
            decision="folder_deleted",
            reason="eligible_sold_and_paid:archive_verified",
            sale_id=sale.id if sale else None,
            sold_at=sale.sold_at if sale else None,
            payment_verified_at=sale.verified_at if sale else None,
            archive_verified=True,
            files_removed=files_removed,
            created_at=utcnow(),
        )
        session.add(log_item)
        log.info("cleanup.folder_deleted", phone=phone, reclaimed_bytes=folder_bytes)

    job.finished_at = utcnow()
    session.flush()

    log.info(
        "cleanup.job_finished",
        job_id=job.id,
        dry_run=dry_run,
        scanned=job.accounts_scanned,
        eligible=job.accounts_eligible,
        cleaned=job.accounts_cleaned,
        skipped=job.accounts_skipped,
        failed=job.accounts_failed,
        reclaimed_bytes=job.reclaimed_bytes,
    )
    return job
