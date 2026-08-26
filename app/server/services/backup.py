"""Backups.

`VACUUM INTO` rather than a file copy: SQLite in WAL mode is not safe to copy while a
writer is live, and a torn backup is worse than none. The vault is archived alongside.

**An unencrypted backup is a second, less-guarded copy of every credential** (**T6**), and
for a while that is exactly what this wrote: a plain zip holding 31 live `.session` files,
openable with no password. Both artefacts are now encrypted with the vault's own data key
before they touch the disk, and the plaintext intermediates are shredded.

Two consequences worth stating rather than hiding:

* **A backup needs the vault unlocked.** The key that encrypts it is the key the passphrase
  unwraps. A scheduled backup while the app is locked is *skipped and reported*, never
  silently downgraded to plaintext — a missed backup shows as an ageing timestamp on the
  health panel, which is the failure you can see.
* **A backup you cannot restore is a hypothesis.** :func:`restore_file` is the other half,
  and `tgsell backup --restore` runs it, so the encryption can never become a one-way door
  of its own.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

from ..config import get_settings
from ..domain.errors import LockedError
from ..infra.db import get_engine, utcnow
from ..infra.logging import get_logger
from ..infra.secrets import secret_box

log = get_logger("backup")

#: What an encrypted artefact is called. The suffix is deliberate: anything in `backups/`
#: without it is a plaintext leftover from before this change and should be deleted.
SUFFIX = ".enc"


def _stamp(now: datetime) -> str:
    return now.strftime("%Y%m%d-%H%M%S")


def _shred(path: Path) -> None:
    """Overwrite the plaintext intermediate before unlinking it."""
    try:
        size = path.stat().st_size
        with path.open("r+b") as handle:
            handle.write(os.urandom(min(size, 1 << 20)))
            handle.flush()
            os.fsync(handle.fileno())
    except OSError:  # pragma: no cover - best effort
        pass
    path.unlink(missing_ok=True)


def _seal(source: Path, target: Path, *, label: str) -> int:
    """Encrypt ``source`` to ``target`` with the vault key, then shred ``source``."""
    blob = secret_box.encrypt(source.read_bytes(), table="backup", column=label, row=target.name)
    assert blob is not None
    target.write_bytes(blob)
    _shred(source)
    return len(blob)


def run_backup(*, keep: int = 14) -> dict:
    settings = get_settings()
    settings.ensure_dirs()

    if not secret_box.unlocked:
        # Never downgrade to plaintext to keep a schedule. Say so instead.
        log.warning("backup.skipped_locked")
        return {
            "skipped": True,
            "reason": (
                "The vault is locked, so a backup could only have been written in plaintext. "
                "Unlock the app and run it again."
            ),
        }

    now = utcnow()
    stamp = _stamp(now)
    scratch = Path(tempfile.mkdtemp(prefix="tgsell-backup-"))
    try:
        raw_db = scratch / f"app-{stamp}.db"
        with get_engine().connect() as connection:
            connection.exec_driver_sql(f"VACUUM INTO '{raw_db.as_posix()}'")
        db_target = settings.backups_dir / f"app-{stamp}.db{SUFFIX}"
        db_bytes = _seal(raw_db, db_target, label="database")

        raw_vault = Path(
            shutil.make_archive(str(scratch / f"vault-{stamp}"), "zip", root_dir=settings.vault_dir)
        )
        vault_target = settings.backups_dir / f"vault-{stamp}.zip{SUFFIX}"
        vault_bytes = _seal(raw_vault, vault_target, label="vault")
    finally:
        shutil.rmtree(scratch, ignore_errors=True)

    removed = _prune(settings.backups_dir, keep)
    log.info("backup.done", db=db_target.name, vault=vault_target.name, pruned=removed)
    return {
        "skipped": False,
        "database": str(db_target),
        "database_bytes": db_bytes,
        "vault_archive": str(vault_target),
        "vault_bytes": vault_bytes,
        "pruned": removed,
        "encrypted": True,
        "note": (
            "Both files are encrypted with the vault key — they are useless without the "
            "passphrase and this machine's keyring. Restore with: tgsell backup --restore <file>"
        ),
    }


def restore_file(source: Path, target: Path) -> Path:
    """Decrypt one backup artefact. The other half of the door.

    Deliberately writes to a path the caller names rather than back over the live data: a
    restore should be inspected before it replaces anything (OPERATIONS §5).
    """
    if not secret_box.unlocked:
        raise LockedError("Unlock the vault before restoring a backup.")
    label = "database" if source.name.startswith("app-") else "vault"
    plain = secret_box.decrypt(source.read_bytes(), table="backup", column=label, row=source.name)
    if plain is None:  # pragma: no cover - decrypt raises rather than returning None
        raise LockedError(f"{source.name} could not be decrypted.")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(plain)
    log.info("backup.restored", source=source.name, target=str(target))
    return target


def _prune(directory: Path, keep: int) -> int:
    """Keep the newest ``keep`` of each kind.

    Counts by prefix rather than by suffix so the plaintext files written before backups
    were encrypted are pruned on the same schedule instead of lingering forever.
    """
    removed = 0
    for prefix in ("app-", "vault-"):
        files = sorted(
            (p for p in directory.glob(f"{prefix}*") if p.is_file()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for stale in files[keep:]:
            try:
                stale.unlink()
                removed += 1
            except OSError:  # pragma: no cover
                pass
    return removed
