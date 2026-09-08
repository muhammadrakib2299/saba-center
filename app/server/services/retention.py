"""Retention: a revoked credential is a liability with no value (**B22**).

After a sale the archived `.session` copy documents nothing that the manifest hash and the
sidecar do not, and it is still a credential-shaped file on disk. It is shredded after the
window; the sidecar and the manifest are kept forever.
"""

from __future__ import annotations

import os
from datetime import timedelta

from sqlalchemy import select

from ..config import get_settings
from ..infra.db import session_scope, utcnow
from ..infra.logging import get_logger
from ..infra.models import Account, Sale
from ..infra.vault import Vault
from . import app_settings, audit, sync_runs

log = get_logger("retention")


def shred(path) -> bool:
    """Overwrite before unlinking. Not forensic-grade, but it beats leaving the key readable
    in free space on a machine that also browses the web."""
    try:
        size = path.stat().st_size
        with path.open("r+b") as handle:
            handle.write(os.urandom(min(size, 1 << 20)))
            handle.flush()
            os.fsync(handle.fileno())
        path.unlink()
        return True
    except OSError:
        return False


def purge_due() -> dict:
    settings = get_settings()
    keep_days = int(app_settings.value("retention_days"))
    cutoff = utcnow() - timedelta(days=keep_days)
    vault = Vault(settings)
    purged: list[str] = []

    with session_scope() as session:
        sold = session.scalars(
            select(Sale).where(Sale.sold_at < cutoff).order_by(Sale.sold_at)
        ).all()
        for sale in sold:
            snapshot = vault.account_dir(sale.account_phone) / "sold" / "account.session"
            if snapshot.is_file() and shred(snapshot):
                purged.append(sale.account_phone)
                audit.record(
                    session,
                    action="account.session_purged",
                    actor="retention",
                    entity_type="account",
                    entity_id=sale.account_phone,
                    note=f"revoked session shredded after {keep_days} days",
                )
        # A live session file for a sold account should not exist at all.
        for account in session.scalars(select(Account).where(Account.availability == "sold")).all():
            live = vault.session_path(account.phone)
            if live.is_file() and account.updated_at and account.updated_at < cutoff:
                shred(live)

    # `sync_runs.prune` was written, documented as "called by the daily purge job", and had
    # no caller at all. The channel pass alone adds 1,440 rows a day.
    with session_scope() as session:
        runs_pruned = sync_runs.prune(session, keep_days=keep_days)
    if runs_pruned:
        log.info("retention.sync_runs_pruned", count=runs_pruned)

    if purged:
        log.info("retention.purged", count=len(purged))
    return {"purged": len(purged), "phones": purged[:50], "retention_days": keep_days}
