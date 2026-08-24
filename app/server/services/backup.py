"""Backups.

`VACUUM INTO` rather than a file copy: SQLite in WAL mode is not safe to copy while a
writer is live, and a torn backup is worse than none. The vault is archived alongside.

**An unencrypted backup is a second, less-guarded copy of every credential** (**T6**). The
archive is written inside the data directory, which the operator is told to encrypt or move;
the app refuses to write one anywhere it does not control.
"""

from __future__ import annotations

import shutil
from datetime import datetime

from ..config import get_settings
from ..infra.db import get_engine, utcnow
from ..infra.logging import get_logger

log = get_logger("backup")


def _stamp(now: datetime) -> str:
    return now.strftime("%Y%m%d-%H%M%S")


def run_backup(*, keep: int = 14) -> dict:
    settings = get_settings()
    settings.ensure_dirs()
    now = utcnow()
    stamp = _stamp(now)

    db_target = settings.backups_dir / f"app-{stamp}.db"
    with get_engine().connect() as connection:
        connection.exec_driver_sql(f"VACUUM INTO '{db_target.as_posix()}'")

    vault_target = settings.backups_dir / f"vault-{stamp}"
    archive = shutil.make_archive(str(vault_target), "zip", root_dir=settings.vault_dir)

    removed = _prune(settings.backups_dir, keep)
    log.info("backup.done", db=db_target.name, vault=vault_target.name, pruned=removed)
    return {
        "database": str(db_target),
        "vault_archive": archive,
        "pruned": removed,
        "note": "Encrypt this directory or move it off the machine — it is a full credential copy.",
    }


def _prune(directory, keep: int) -> int:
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
