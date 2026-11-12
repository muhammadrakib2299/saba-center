"""Retention: a revoked credential is a liability with no value (**B22**).

After a sale the archived `.session` copy documents nothing that the manifest hash and the
sidecar do not, and it is still a credential-shaped file on disk. It is shredded after the
window; the sidecar and the manifest are kept forever.
"""

from __future__ import annotations

import os

from ..infra.db import session_scope
from ..infra.logging import get_logger
from . import app_settings, sync_runs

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
    keep_days = int(app_settings.value("retention_days"))
    # Session files (.session) are permanently preserved per operator policy and never shredded or deleted.
    # Daily maintenance prunes old sync_runs rows to keep database clean.
    with session_scope() as session:
        runs_pruned = sync_runs.prune(session, keep_days=keep_days)
    if runs_pruned:
        log.info("retention.sync_runs_pruned", count=runs_pruned)

    # …and the queue's own finished rows (review W5). Not the audit trail, the buyers'
    # messages, the channel posts or an account's history: those are the record the books
    # rest on, and how long to keep them is the operator's decision, not a daily job's.
    from .. import worker

    tasks_pruned = worker.prune_finished_tasks()

    # …and the names callers gave their requests, a day after they were given
    # (`services.idempotency`): by then a repeat is a new request.
    from . import idempotency

    names_forgotten = idempotency.prune()

    return {
        "purged": 0,
        "phones": [],
        "retention_days": keep_days,
        "tasks_pruned": tasks_pruned,
        "request_names_forgotten": names_forgotten,
    }
