"""The sale is written *before* the credential is destroyed — and that order only means
something if the write is on disk when `log_out()` runs.

In WAL mode with ``synchronous=NORMAL`` a committed transaction is not fsynced until the next
checkpoint, so a power cut — the exact case the three startup recovery passes are built for —
can roll back the step-2 sale commit and the step-3 journal *after* step 4 has deleted the
auth key: a destroyed account with no sale row, the ordering `settlement.py` says must never
occur. ``synchronous=FULL`` is one fsync per commit, which at this installation's volume is
nothing, and it makes "sale first" true on disk as well as in code.
"""

from __future__ import annotations

from sqlalchemy import text

from app.server.config import get_settings
from app.server.infra.db import build_engine


def test_every_commit_is_fsynced_before_the_door_opens() -> None:
    engine = build_engine(get_settings())
    try:
        with engine.connect() as connection:
            journal = connection.execute(text("PRAGMA journal_mode")).scalar()
            synchronous = connection.execute(text("PRAGMA synchronous")).scalar()
    finally:
        engine.dispose()
    assert journal == "wal"
    # 2 is FULL; 1 is NORMAL, which under WAL is durable against a crash but not a power cut.
    assert synchronous == 2
