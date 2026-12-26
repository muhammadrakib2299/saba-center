"""Automated tests for Permanent Account Archive Database & 7-Day Cleanup System."""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.server.config import Settings
from app.server.domain.errors import LockedError
from app.server.domain.states import Availability, Liveness
from app.server.infra.db import utcnow
from app.server.infra.models import (
    Account,
    AccountArchive,
    ArchiveFile,
    Base,
    Buyer,
    CleanupLog,
    Sale,
)
from app.server.infra.secrets import secret_box
from app.server.infra.vault import Vault
from app.server.services.archive import restore_account
from app.server.services.cleanup import run_cleanup_job


@pytest.fixture
def test_env():
    """Create an isolated temporary environment with disposable DB and vault directory."""
    temp_dir = tempfile.mkdtemp(prefix="tgsell_archive_test_")
    db_path = Path(temp_dir) / "test.db"
    vault_dir = Path(temp_dir) / "vault"
    accounts_dir = vault_dir / "accounts"
    accounts_dir.mkdir(parents=True, exist_ok=True)

    db_url = f"sqlite:///{db_path.as_posix()}"
    settings = Settings(
        data_dir=Path(temp_dir),
        vault_dir=vault_dir,
        database_url=db_url,
    )
    engine = create_engine(db_url)
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)

    # Unlock secret box with a 32-byte test data encryption key (DEK)
    secret_box.unlock(b"12345678901234567890123456789012")

    yield {
        "temp_dir": temp_dir,
        "settings": settings,
        "vault": Vault(settings),
        "session_factory": session_factory,
        "engine": engine,
    }

    secret_box.lock()
    shutil.rmtree(temp_dir, ignore_errors=True)


def _seed_account_folder(
    vault: Vault,
    phone: str,
    *,
    sidecar_data: dict | None = None,
    session_bytes: bytes = b"test-session-database-content-123",
) -> Path:
    folder = vault.account_dir(phone)
    folder.mkdir(parents=True, exist_ok=True)

    # Session file
    (folder / "account.session").write_bytes(session_bytes)

    # Credential file
    (folder / "credential.enc").write_bytes(b"test-encrypted-credential-blob")

    # Sidecar file
    data = sidecar_data or {
        "phone": phone,
        "app_version": "12.2.0",
        "device": "Google Pixel 8",
        "reg_country": "us",
        "user_id": 99887766,
    }
    (folder / "sidecar.json").write_text(json.dumps(data), encoding="utf-8")
    return folder


def test_ineligible_accounts_are_never_deleted(test_env):
    """Test that unpaid, pending, rejected, recent, and non-sold accounts are never deleted."""
    session_factory = test_env["session_factory"]
    vault = test_env["vault"]
    now = utcnow()
    ten_days_ago = now - timedelta(days=10)
    two_days_ago = now - timedelta(days=2)

    with session_factory() as session:
        # Seed Buyer
        buyer = Buyer(key="tglion", display_name="TG-Lion", bot_handle="tglion_bot")
        session.add(buyer)
        session.flush()

        # 1. Unpaid sale (verified_at IS NULL)
        p1 = "1000000001"
        _seed_account_folder(vault, p1)
        a1 = Account(
            phone=p1,
            availability=Availability.SOLD,
            liveness=Liveness.DEAD,
            vault_path=str(vault.account_dir(p1)),
        )
        s1 = Sale(
            buyer_id=buyer.id,
            account_phone=p1,
            price_cents=100,
            sold_at=ten_days_ago,
            verified_at=None,
        )
        session.add_all([a1, s1])

        # 2. Rejected sale (rejected_at IS NOT NULL)
        p2 = "1000000002"
        _seed_account_folder(vault, p2)
        a2 = Account(
            phone=p2,
            availability=Availability.SOLD,
            liveness=Liveness.DEAD,
            vault_path=str(vault.account_dir(p2)),
        )
        s2 = Sale(
            buyer_id=buyer.id,
            account_phone=p2,
            price_cents=100,
            sold_at=ten_days_ago,
            verified_at=ten_days_ago,
            rejected_at=now,
        )
        session.add_all([a2, s2])

        # 3. Blocked sale (blocked_at IS NOT NULL)
        p3 = "1000000003"
        _seed_account_folder(vault, p3)
        a3 = Account(
            phone=p3,
            availability=Availability.SOLD,
            liveness=Liveness.DEAD,
            vault_path=str(vault.account_dir(p3)),
        )
        s3 = Sale(
            buyer_id=buyer.id,
            account_phone=p3,
            price_cents=100,
            sold_at=ten_days_ago,
            verified_at=ten_days_ago,
            blocked_at=now,
        )
        session.add_all([a3, s3])

        # 4. Sold too recently (verified 2 days ago < 7 days cooldown)
        p4 = "1000000004"
        _seed_account_folder(vault, p4)
        a4 = Account(
            phone=p4,
            availability=Availability.SOLD,
            liveness=Liveness.DEAD,
            vault_path=str(vault.account_dir(p4)),
        )
        s4 = Sale(
            buyer_id=buyer.id,
            account_phone=p4,
            price_cents=100,
            sold_at=two_days_ago,
            verified_at=two_days_ago,
        )
        session.add_all([a4, s4])

        # 5. Non-sold account (e.g. sellable, in *Active*)
        p5 = "1000000005"
        _seed_account_folder(vault, p5)
        a5 = Account(
            phone=p5,
            availability=Availability.SELLABLE,
            liveness=Liveness.ALIVE,
            vault_path=str(vault.account_dir(p5)),
        )
        session.add(a5)

        session.commit()

        # Run live cleanup job
        job = run_cleanup_job(
            session,
            dry_run=False,
            cooldown_days=7,
            settings=test_env["settings"],
            target_phones=[p1, p2, p3, p4, p5],
        )

        session.commit()

        assert job.accounts_cleaned == 0
        assert job.accounts_skipped == 5

        # Verify on-disk folders still exist completely
        assert vault.account_dir(p1).is_dir()
        assert vault.account_dir(p2).is_dir()
        assert vault.account_dir(p3).is_dir()
        assert vault.account_dir(p4).is_dir()
        assert vault.account_dir(p5).is_dir()


def test_dry_run_reports_without_deleting_files(test_env):
    """Test that dry-run mode accurately identifies eligible accounts without deleting anything."""
    session_factory = test_env["session_factory"]
    vault = test_env["vault"]
    now = utcnow()
    eight_days_ago = now - timedelta(days=8)

    with session_factory() as session:
        buyer = Buyer(key="tg_get", display_name="TG GET", bot_handle="tg_get_bot")
        session.add(buyer)
        session.flush()

        phone = "2000000001"
        folder = _seed_account_folder(vault, phone)
        acc = Account(
            phone=phone,
            availability=Availability.SOLD,
            liveness=Liveness.DEAD,
            vault_path=str(folder),
        )
        sale = Sale(
            buyer_id=buyer.id,
            account_phone=phone,
            price_cents=150,
            sold_at=eight_days_ago,
            verified_at=eight_days_ago,
        )
        session.add_all([acc, sale])
        session.commit()

        # Execute Dry Run
        job = run_cleanup_job(
            session,
            dry_run=True,
            cooldown_days=7,
            settings=test_env["settings"],
            target_phones=[phone],
        )
        session.commit()

        assert job.dry_run is True
        assert job.accounts_eligible == 1
        assert job.accounts_cleaned == 1
        assert job.reclaimed_bytes > 0

        # Folder MUST still be intact on disk
        assert folder.is_dir()
        assert (folder / "account.session").is_file()
        assert (folder / "sidecar.json").is_file()

        # Cleanup log decision check
        logs = session.scalars(select(CleanupLog).where(CleanupLog.job_id == job.id)).all()
        assert len(logs) == 1
        assert logs[0].decision == "dry_run_eligible"


def test_eligible_account_is_archived_verified_and_cleaned(test_env):
    """Test that an account confirmed paid >= 7 days is permanently archived and safely deleted."""
    session_factory = test_env["session_factory"]
    vault = test_env["vault"]
    now = utcnow()
    ten_days_ago = now - timedelta(days=10)

    with session_factory() as session:
        buyer = Buyer(key="newone", display_name="NewOne Receiver", bot_handle="newone_bot")
        session.add(buyer)
        session.flush()

        phone = "3000000001"
        raw_session_bytes = b"real-telethon-auth-session-key-payload"
        sidecar = {
            "phone": phone,
            "user_id": 1234567,
            "device": "Xiaomi 13",
            "app_version": "12.5.1",
            "reg_country": "gb",
        }
        folder = _seed_account_folder(
            vault, phone, sidecar_data=sidecar, session_bytes=raw_session_bytes
        )
        expected_session_sha = hashlib.sha256(raw_session_bytes).hexdigest()

        acc = Account(
            phone=phone,
            telegram_user_id=1234567,
            country_iso="GB",
            availability=Availability.SOLD,
            liveness=Liveness.DEAD,
            vault_path=str(folder),
        )
        sale = Sale(
            buyer_id=buyer.id,
            account_phone=phone,
            price_cents=180,
            sold_at=ten_days_ago,
            verified_at=ten_days_ago,
        )
        session.add_all([acc, sale])
        session.commit()

        # Run LIVE cleanup job
        job = run_cleanup_job(
            session,
            dry_run=False,
            cooldown_days=7,
            settings=test_env["settings"],
            target_phones=[phone],
        )
        session.commit()

        assert job.dry_run is False
        assert job.accounts_eligible == 1
        assert job.accounts_cleaned == 1
        assert job.accounts_failed == 0

        # Everything but the session file goes; the session file is kept for good.
        assert sorted(p.name for p in folder.rglob("*")) == ["account.session"]
        assert (folder / "account.session").read_bytes() == raw_session_bytes
        assert job.reclaimed_bytes == sum(
            len(b) for b in (b"test-encrypted-credential-blob", json.dumps(sidecar).encode())
        )

        # Database Archive record MUST exist and be queryable
        arch = session.scalar(select(AccountArchive).where(AccountArchive.phone == phone))
        assert arch is not None
        assert arch.cleanup_status == "folder_deleted"
        assert arch.folder_cleaned_at is not None
        assert arch.telegram_user_id == 1234567
        assert arch.country_iso == "GB"
        assert arch.price_cents == 180
        assert arch.buyer_name == "NewOne Receiver"
        assert arch.sidecar_metadata["device"] == "Xiaomi 13"

        # Check preserved ArchiveFiles
        files = {f.filename: f for f in arch.files}
        assert "account.session" in files
        assert "sidecar.json" in files
        assert "credential.enc" in files
        assert files["account.session"].sha256_checksum == expected_session_sha
        assert files["account.session"].is_encrypted is True
        assert files["account.session"].encrypted_payload is not None

        # Verify CleanupLog audit entry
        cl = session.scalar(select(CleanupLog).where(CleanupLog.phone == phone))
        assert cl is not None
        assert cl.decision == "folder_deleted"
        assert cl.archive_verified is True

        # The next sweep finds the kept session and nothing else: already cleaned, nothing
        # re-archived, nothing reclaimed twice.
        archived_files = len(arch.files)
        again = run_cleanup_job(
            session,
            dry_run=False,
            cooldown_days=7,
            settings=test_env["settings"],
            target_phones=[phone],
        )
        session.commit()
        assert again.accounts_cleaned == 1
        assert again.reclaimed_bytes == 0
        logs = session.scalars(
            select(CleanupLog).where(CleanupLog.job_id == again.id, CleanupLog.phone == phone)
        ).all()
        assert [(log.decision, log.reason) for log in logs] == [
            ("already_cleaned", "eligible_sold_and_paid:only_sessions_kept")
        ]
        session.refresh(arch)
        assert len(arch.files) == archived_files
        assert (folder / "account.session").read_bytes() == raw_session_bytes


def test_restore_reconstitutes_exact_original_folder(test_env):
    """Test that restore_account reconstitutes deleted folders and validates SHA-256 integrity."""
    session_factory = test_env["session_factory"]
    vault = test_env["vault"]
    now = utcnow()
    nine_days_ago = now - timedelta(days=9)

    with session_factory() as session:
        buyer = Buyer(key="botstar", display_name="BOT - STAR", bot_handle="botstar_bot")
        session.add(buyer)
        session.flush()

        phone = "4000000001"
        session_bytes = b"my-special-session-data-to-restore"
        sidecar_dict = {"phone": phone, "user_id": 776655, "device": "Samsung Galaxy S24"}
        folder = _seed_account_folder(
            vault, phone, sidecar_data=sidecar_dict, session_bytes=session_bytes
        )

        acc = Account(
            phone=phone,
            availability=Availability.SOLD,
            liveness=Liveness.DEAD,
            vault_path=str(folder),
        )
        sale = Sale(
            buyer_id=buyer.id,
            account_phone=phone,
            price_cents=200,
            sold_at=nine_days_ago,
            verified_at=nine_days_ago,
        )
        session.add_all([acc, sale])
        session.commit()

        # Run live cleanup which archives and deletes the folder
        run_cleanup_job(
            session,
            dry_run=False,
            cooldown_days=7,
            settings=test_env["settings"],
            target_phones=[phone],
        )
        session.commit()

        assert sorted(p.name for p in folder.rglob("*")) == ["account.session"]

        # Now test RESTORATION
        result = restore_account(session, phone, settings=test_env["settings"])
        assert result["phone"] == phone
        assert folder.is_dir()
        assert (folder / "account.session").is_file()
        assert (folder / "sidecar.json").is_file()

        # Verify byte-for-byte fidelity and hash
        restored_session = (folder / "account.session").read_bytes()
        assert restored_session == session_bytes

        restored_sidecar = json.loads((folder / "sidecar.json").read_text(encoding="utf-8"))
        assert restored_sidecar["device"] == "Samsung Galaxy S24"


def test_historical_research_queries_work_after_folder_deletion(test_env):
    """Verify that all future research SQL queries function on account_archives after folder deletion."""
    session_factory = test_env["session_factory"]
    vault = test_env["vault"]
    now = utcnow()
    ten_days_ago = now - timedelta(days=10)

    with session_factory() as session:
        buyer = Buyer(key="tglion", display_name="TG-Lion", bot_handle="tglion_bot")
        session.add(buyer)
        session.flush()

        phone = "5000000001"
        folder = _seed_account_folder(vault, phone)
        acc = Account(
            phone=phone,
            country_iso="PT",
            availability=Availability.SOLD,
            liveness=Liveness.DEAD,
            vault_path=str(folder),
        )
        sale = Sale(
            buyer_id=buyer.id,
            account_phone=phone,
            account_country_iso="PT",
            price_cents=120,
            sold_at=ten_days_ago,
            verified_at=ten_days_ago,
        )
        session.add_all([acc, sale])
        session.commit()

        # Archive and clean up folder
        run_cleanup_job(
            session,
            dry_run=False,
            cooldown_days=7,
            settings=test_env["settings"],
            target_phones=[phone],
        )
        session.commit()

        # Query 1: Sales grouped by country and buyer
        res1 = session.execute(
            select(
                AccountArchive.buyer_name,
                AccountArchive.country_iso,
                AccountArchive.price_cents,
            ).where(AccountArchive.cleanup_status == "folder_deleted")
        ).all()
        assert len(res1) == 1
        assert res1[0][0] == "TG-Lion"
        assert res1[0][1] == "PT"
        assert res1[0][2] == 120

        # Query 2: Reconstructed timeline/decay time
        arch = session.scalar(select(AccountArchive).where(AccountArchive.phone == phone))
        assert arch is not None
        assert arch.sold_at is not None
        assert arch.payment_verified_at is not None
        assert arch.folder_cleaned_at is not None


def test_locked_vault_never_deletes_an_unarchivable_folder(test_env):
    """A locked vault cannot seal a payload, so nothing may be archived *or* deleted.

    The regression this pins: `archive_account` used to skip encryption when the vault was
    locked and still return successfully, writing `ArchiveFile` rows carrying a size and a
    checksum and no content. Its own verification passed, because it hashed the file on disk
    and compared it with the hash taken from that same file moments earlier. `run_cleanup_job`
    read the clean return as permission to `rmtree` the folder, and `restore_account` refuses
    a row with no payload — so the session file, which *is* the account, was gone for good.
    """
    session_factory = test_env["session_factory"]
    vault = test_env["vault"]
    now = utcnow()
    long_ago = now - timedelta(days=30)

    phone = "1000009999"
    folder = _seed_account_folder(vault, phone)

    with session_factory() as session:
        buyer = Buyer(key="tglion", display_name="TG-Lion", bot_handle="tglion_bot")
        session.add(buyer)
        session.flush()
        session.add(
            Account(
                phone=phone,
                availability=Availability.SOLD,
                liveness=Liveness.DEAD,
                vault_path=str(folder),
            )
        )
        session.add(
            Sale(
                buyer_id=buyer.id,
                account_phone=phone,
                price_cents=120,
                sold_at=long_ago,
                verified_at=long_ago,
            )
        )
        session.commit()

    secret_box.lock()
    try:
        with session_factory() as session, pytest.raises(LockedError):
            run_cleanup_job(
                session,
                dry_run=False,
                cooldown_days=7,
                settings=test_env["settings"],
                target_phones=[phone],
            )
    finally:
        secret_box.unlock(b"12345678901234567890123456789012")

    # The one thing that must be true: the credential is still on disk.
    assert folder.is_dir()
    assert (folder / "account.session").read_bytes() == b"test-session-database-content-123"

    # And nothing was recorded as preserved when it was not.
    with session_factory() as session:
        files = session.scalars(select(ArchiveFile).where(ArchiveFile.phone == phone)).all()
        assert [f for f in files if not f.encrypted_payload] == []


def test_cleanup_refuses_to_delete_what_the_archive_did_not_preserve(test_env, monkeypatch):
    """The guard immediately before the irreversible step, checked from the other side.

    `run_cleanup_job` archives and then deletes, so in normal operation the archive is always
    fresh. This pins the case that made the original bug catastrophic rather than merely
    wrong: an archive step that returns successfully without preserving anything. The folder
    must survive it, and the job must say so.
    """
    session_factory = test_env["session_factory"]
    vault = test_env["vault"]
    long_ago = utcnow() - timedelta(days=30)

    phone = "1000008888"
    folder = _seed_account_folder(vault, phone)

    with session_factory() as session:
        buyer = Buyer(key="tglion", display_name="TG-Lion", bot_handle="tglion_bot")
        session.add(buyer)
        session.flush()
        session.add(
            Account(
                phone=phone,
                availability=Availability.SOLD,
                liveness=Liveness.DEAD,
                vault_path=str(folder),
            )
        )
        session.add(
            Sale(
                buyer_id=buyer.id,
                account_phone=phone,
                price_cents=120,
                sold_at=long_ago,
                verified_at=long_ago,
            )
        )
        session.commit()

    def _archive_nothing(session, phone, *, settings=None, cleanup_job_id=None):
        """An archive that books the account and preserves not one byte of it."""
        archive = AccountArchive(
            phone=phone, cleanup_status="archived", created_at=utcnow(), updated_at=utcnow()
        )
        session.add(archive)
        session.flush()
        return archive

    monkeypatch.setattr(
        "app.server.services.cleanup.archive_service.archive_account", _archive_nothing
    )

    with session_factory() as session:
        job = run_cleanup_job(
            session,
            dry_run=False,
            cooldown_days=7,
            settings=test_env["settings"],
            target_phones=[phone],
        )
        session.commit()
        assert job.accounts_failed == 1
        assert job.accounts_cleaned == 0
        decisions = [
            log.decision
            for log in session.scalars(select(CleanupLog).where(CleanupLog.job_id == job.id))
        ]
        assert "failed_archive_incomplete" in decisions

    # The whole point: the credential is still there.
    assert folder.is_dir()
    assert (folder / "account.session").read_bytes() == b"test-session-database-content-123"
