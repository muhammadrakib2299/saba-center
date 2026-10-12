"""Permanent Account Archival Service.

Preserves the complete historical record of every account in the database even after
its physical folder in data/vault/accounts/<phone> is deleted.

Guarantees:
- Normalized, queryable schema for cohort, financial, and lifecycle research.
- Cryptographic SHA-256 checksums recorded and verified before any folder deletion.
- AES-256-GCM encryption of sensitive file payloads via vault key (secret_box).
- Byte-for-byte lossless restore capability for full account recovery.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import Settings, get_settings
from ..domain.errors import AppError, LockedError
from ..infra.db import utcnow
from ..infra.logging import get_logger
from ..infra.models import (
    Account,
    AccountArchive,
    AccountEvent,
    ArchiveFile,
    Buyer,
    ImportItem,
    ImportRun,
    Offer,
    Sale,
    SaleAdjustment,
    Transcript,
)
from ..infra.secrets import secret_box
from ..infra.vault import Vault, sha256_file

log = get_logger("archive")


class ArchiveError(AppError):
    code = "archive.error"
    http_status = 500
    title = "Account Archival Error"


class ArchiveVerificationError(ArchiveError):
    code = "archive.verification_failed"
    http_status = 500
    title = "Archive Verification Failed"


def _read_sidecar_dict(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return {}


def archive_account(
    session: Session,
    phone: str,
    *,
    settings: Settings | None = None,
    cleanup_job_id: int | None = None,
) -> AccountArchive:
    """Compile and commit the complete permanent archive for one account.

    Cryptographically hashes and seals all existing vault files before returning.
    """
    settings = settings or get_settings()
    vault = Vault(settings)
    directory = vault.account_dir(phone)

    # 1. Look up existing Account row (if any)
    account = session.scalar(select(Account).where(Account.phone == phone))

    # 2. Look up existing Sale and related records
    sale = session.scalar(select(Sale).where(Sale.account_phone == phone).order_by(Sale.id.desc()))
    buyer = session.get(Buyer, sale.buyer_id) if sale and sale.buyer_id else None

    # Adjustments
    adjustments_sum = 0
    if sale:
        adjustments = session.scalars(
            select(SaleAdjustment).where(SaleAdjustment.sale_id == sale.id)
        ).all()
        adjustments_sum = sum(adj.delta_cents for adj in adjustments)

    # Offers summary
    offers = session.scalars(
        select(Offer).where(Offer.account_phone == phone).order_by(Offer.id)
    ).all()
    offers_summary = []
    for off in offers:
        tr = session.scalar(select(Transcript).where(Transcript.offer_id == off.id))
        offers_summary.append(
            {
                "offer_id": off.id,
                "buyer_id": off.buyer_id,
                "attempt_no": off.attempt_no,
                "state": off.state.value if hasattr(off.state, "value") else str(off.state),
                "verdict": off.verdict.value
                if off.verdict and hasattr(off.verdict, "value")
                else (str(off.verdict) if off.verdict else None),
                "quoted_price_cents": off.quoted_price_cents,
                "price_cents": off.price_cents,
                "price_source": off.price_source,
                "error_code": off.error_code,
                "error_detail": off.error_detail,
                "queued_at": off.queued_at.isoformat() if off.queued_at else None,
                "settled_at": off.settled_at.isoformat() if off.settled_at else None,
                "raw_reply": tr.raw_reply if tr else None,
            }
        )

    # 3. Provenance & Import History
    import_items = session.scalars(
        select(ImportItem).where(ImportItem.phone == phone).order_by(ImportItem.id)
    ).all()
    import_history = [
        {
            "import_id": item.import_id,
            "outcome": item.outcome.value if hasattr(item.outcome, "value") else str(item.outcome),
            "detail": item.detail,
            "country_iso": item.country_iso,
            "created_at": item.created_at.isoformat() if item.created_at else None,
        }
        for item in import_items
    ]

    import_run = None
    if account and account.import_id:
        import_run = session.get(ImportRun, account.import_id)

    # 4. Lifecycle History from AccountEvents
    events = []
    if account:
        ev_rows = session.scalars(
            select(AccountEvent)
            .where(AccountEvent.account_id == account.id)
            .order_by(AccountEvent.at)
        ).all()
        events = [
            {
                "at": ev.at.isoformat(),
                "kind": ev.kind.value if hasattr(ev.kind, "value") else str(ev.kind),
                "from_state": ev.from_state,
                "to_state": ev.to_state,
                "actor": ev.actor,
                "detail": ev.detail,
            }
            for ev in ev_rows
        ]

    # 5. Sidecar & Device Metadata from Disk
    sidecar_data = _read_sidecar_dict(vault.sidecar_path(phone))
    device_fp = account.device_fingerprint if account and account.device_fingerprint else {}
    if not device_fp and sidecar_data:
        device_fp = {
            k: sidecar_data.get(k)
            for k in (
                "app_version",
                "device",
                "sdk",
                "system_lang_code",
                "lang_pack",
                "app_id",
                "app_hash",
            )
            if k in sidecar_data
        }

    # 6. Diagnostics
    diagnostics = {
        "verify_result": account.verify_result if account else None,
        "last_verified_at": account.last_verified_at.isoformat()
        if account and account.last_verified_at
        else None,
        "dialogs": account.dialogs if account else {},
        "other_sessions": account.other_sessions if account else None,
        "other_sessions_detail": account.other_sessions_detail if account else None,
        "unreachable_since": account.unreachable_since.isoformat()
        if account and account.unreachable_since
        else None,
        "unreachable_attempts": account.unreachable_attempts if account else 0,
        "held_reason": account.held_reason if account else None,
        "disposition": account.disposition.value if account and account.disposition else None,
        "notes": account.notes if account else None,
    }

    # 7. Upsert AccountArchive
    archive = session.scalar(select(AccountArchive).where(AccountArchive.phone == phone))
    now = utcnow()

    price_cents = sale.price_cents if sale else (account.cost_cents if account else None)
    net_proceeds = (sale.price_cents + adjustments_sum) if sale else None

    if archive is None:
        archive = AccountArchive(
            phone=phone,
            telegram_user_id=account.telegram_user_id if account else sidecar_data.get("user_id"),
            country_iso=account.country_iso
            if account
            else (sale.account_country_iso if sale else None),
            dial_code=account.dial_code if account else None,
            country_source=account.country_source.value
            if account and hasattr(account.country_source, "value")
            else (str(account.country_source) if account else None),
            first_name=account.first_name if account else (sidecar_data.get("first_name") or ""),
            last_name=account.last_name if account else (sidecar_data.get("last_name") or ""),
            username=account.username if account else (sidecar_data.get("username") or ""),
            reg_provider=account.reg_provider if account else sidecar_data.get("reg_provider"),
            reg_outcome=account.reg_outcome if account else sidecar_data.get("reg_outcome"),
            register_time=account.register_time if account else None,
            device_fingerprint=device_fp,
            sidecar_metadata=sidecar_data,
            cost_cents=account.cost_cents if account else None,
            currency=sale.currency if sale else "USD",
            import_id=account.import_id
            if account
            else (import_items[0].import_id if import_items else None),
            import_source_path=import_run.source_path if import_run else None,
            imported_at=account.imported_at
            if account
            else (import_run.started_at if import_run else None),
            import_history=import_history,
            lifecycle_history=events,
            diagnostics=diagnostics,
            sale_id=sale.id if sale else None,
            buyer_id=sale.buyer_id if sale else None,
            buyer_name=buyer.display_name if buyer else None,
            price_cents=price_cents,
            quoted_price_cents=sale.quoted_price_cents if sale else None,
            price_source=sale.price_source if sale else None,
            raw_price_line=sale.raw_price_line if sale else None,
            sold_at=sale.sold_at if sale else None,
            payment_verified_at=sale.verified_at if sale else None,
            sale_adjustments_cents=adjustments_sum,
            net_proceeds_cents=net_proceeds,
            offers_summary=offers_summary,
            cleanup_status="archived",
            cleanup_job_id=cleanup_job_id,
            created_at=now,
            updated_at=now,
        )
        session.add(archive)
        session.flush()
    else:
        # Update mutable fields
        archive.telegram_user_id = archive.telegram_user_id or (
            account.telegram_user_id if account else None
        )
        archive.device_fingerprint = device_fp or archive.device_fingerprint
        archive.sidecar_metadata = sidecar_data or archive.sidecar_metadata
        archive.import_history = import_history or archive.import_history
        archive.lifecycle_history = events or archive.lifecycle_history
        archive.diagnostics = diagnostics
        archive.offers_summary = offers_summary
        if sale:
            archive.sale_id = sale.id
            archive.buyer_id = sale.buyer_id
            archive.buyer_name = buyer.display_name if buyer else archive.buyer_name
            archive.price_cents = price_cents
            archive.quoted_price_cents = sale.quoted_price_cents
            archive.sold_at = sale.sold_at
            archive.payment_verified_at = sale.verified_at
            archive.sale_adjustments_cents = adjustments_sum
            archive.net_proceeds_cents = net_proceeds
        archive.cleanup_job_id = cleanup_job_id or archive.cleanup_job_id
        archive.updated_at = now
        session.flush()

    # 8. Archive and seal on-disk files
    if directory.is_dir():
        # Clean existing ArchiveFile rows for this archive to ensure exact refresh
        for old_file in list(archive.files):
            session.delete(old_file)
        session.flush()

        disk_files: list[tuple[str, Path]] = []
        for p in directory.iterdir():
            if p.is_file():
                disk_files.append((p.name, p))
            elif p.is_dir() and p.name == "sold":
                for sp in p.iterdir():
                    if sp.is_file():
                        disk_files.append((f"sold/{sp.name}", sp))

        # **A locked vault cannot preserve anything, and must not pretend to.**
        #
        # The payload is sealed with the vault key, so with the vault locked this wrote rows
        # carrying a size and a checksum and *no content at all* — and step 9 below still
        # passed, because it hashes the live file and compares it to the hash taken from that
        # same live file a moment earlier. `cleanup.run_cleanup_job` reads a clean return as
        # permission to `rmtree` the folder, and `restore_account` refuses a row with no
        # payload outright: the session file — the account — would be gone for good.
        #
        # `LockedError` is what the worker defers on (it gives the attempt back and retries
        # past human reaction time), so the scheduled 7-day cleanup now waits for the
        # passphrase instead of destroying the stock it was asked to archive.
        if disk_files and not secret_box.unlocked:
            raise LockedError(
                f"The vault is locked, so {phone}'s files cannot be sealed into the permanent "
                "archive. Nothing was archived and nothing was deleted — unlock the vault and "
                "run this again.",
            )

        for rel_name, fpath in disk_files:
            content = fpath.read_bytes()
            size = len(content)
            digest = hashlib.sha256(content).hexdigest()

            encrypted = secret_box.encrypt(
                content,
                table="archive_files",
                column=rel_name.replace("/", "_"),
                row=phone,
            )

            af = ArchiveFile(
                archive_id=archive.id,
                phone=phone,
                filename=rel_name,
                file_size_bytes=size,
                sha256_checksum=digest,
                is_encrypted=bool(encrypted is not None),
                encrypted_payload=encrypted,
                archived_at=now,
            )
            session.add(af)

        session.flush()

        # 9. Verification check: every disk file is preserved, sealed, and readable back.
        #
        # The checksum comparison alone proved only that the file had not changed while we
        # read it — it said nothing about whether anything was actually *kept*. What makes
        # the deletion downstream safe is the round trip: decrypt what was stored and check
        # it hashes to the file on disk.
        for rel_name, fpath in disk_files:
            disk_sha = sha256_file(fpath)
            db_file = session.scalar(
                select(ArchiveFile).where(
                    ArchiveFile.archive_id == archive.id,
                    ArchiveFile.filename == rel_name,
                )
            )
            if db_file is None or db_file.sha256_checksum != disk_sha:
                raise ArchiveVerificationError(
                    f"Cryptographic checksum verification failed for {rel_name} on {phone}"
                )
            if not db_file.is_encrypted or not db_file.encrypted_payload:
                raise ArchiveVerificationError(
                    f"{rel_name} on {phone} was recorded without a sealed payload; "
                    "the archive holds no copy of it."
                )
            restored = secret_box.decrypt(
                db_file.encrypted_payload,
                table="archive_files",
                column=rel_name.replace("/", "_"),
                row=phone,
            )
            if hashlib.sha256(restored).hexdigest() != disk_sha:
                raise ArchiveVerificationError(
                    f"The sealed copy of {rel_name} on {phone} does not read back as the "
                    "original. Nothing may be deleted on this archive."
                )

    log.info("archive.account_saved", phone=phone, archive_id=archive.id)
    return archive


def restore_account(
    session: Session,
    phone: str,
    *,
    target_dir: Path | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Reconstitute an account folder on disk from its permanent archive.

    Verifies SHA-256 checksums of decrypted payloads against stored hashes.
    """
    settings = settings or get_settings()
    vault = Vault(settings)
    out_dir = target_dir or vault.account_dir(phone)

    archive = session.scalar(select(AccountArchive).where(AccountArchive.phone == phone))
    if archive is None:
        raise ArchiveError(f"No permanent archive found for phone {phone}.")

    if not archive.files:
        raise ArchiveError(f"Archive for {phone} has no preserved files.")

    if not secret_box.unlocked:
        raise ArchiveError("Cannot restore encrypted account files while the vault is locked.")

    restored_files = []
    total_bytes = 0

    for af in archive.files:
        dest_path = out_dir / af.filename
        dest_path.parent.mkdir(parents=True, exist_ok=True)

        if af.is_encrypted:
            if not af.encrypted_payload:
                raise ArchiveError(f"Encrypted payload missing for {af.filename} on {phone}.")
            data = secret_box.decrypt(
                af.encrypted_payload,
                table="archive_files",
                column=af.filename.replace("/", "_"),
                row=phone,
            )
        else:
            raise ArchiveError(f"Plaintext storage not supported for {af.filename}.")

        # Checksum verification
        actual_sha = hashlib.sha256(data).hexdigest()
        if actual_sha != af.sha256_checksum:
            raise ArchiveVerificationError(
                f"Restoration checksum mismatch for {af.filename}: expected {af.sha256_checksum}, got {actual_sha}"
            )

        dest_path.write_bytes(data)
        restored_files.append(af.filename)
        total_bytes += len(data)

    log.info("archive.account_restored", phone=phone, files=len(restored_files), bytes=total_bytes)
    return {
        "phone": phone,
        "restored_directory": str(out_dir),
        "files": restored_files,
        "total_bytes": total_bytes,
    }
