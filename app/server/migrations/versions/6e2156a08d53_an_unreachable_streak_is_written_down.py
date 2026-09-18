"""an unreachable streak is written down

Three columns on ``accounts`` for the retry ladder (§260): ``unreachable_since``,
``unreachable_attempts`` and ``unreachable_last_at``. Verification sets them on a dial that never
reached Telegram's answer and clears them on any answer; the hourly ``unreachable_sweep`` retries
by them, and the proposal to mark an account dead reads them.

**The rows already unreachable are given their streak from the audit trail**, which has recorded
every such dial as ``account.verify_unreachable`` (entity: the number). A streak starts after the
last time Telegram answered (``last_verified_at``), so only the events after it are counted; a row
whose events are gone starts from its import, with nothing counted — the ladder then proves the
attempts itself before the proposal can name it.

A sold account is left out: its last dial may have been unreachable, but a sold account is never
dialled again, so a streak on it would be a fact nothing could ever end.

On the operator's laptop, 2026-09-18, that is the 86 accounts stuck at *unknown* — every one
marked dead by hand, never answered by Telegram, with credentials and an exit.

Revision ID: 6e2156a08d53
Revises: 473c16eecb5b
Create Date: 2026-09-18 09:40:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import app.server.infra.db  # custom UtcDateTime type

revision = "6e2156a08d53"
down_revision = "473c16eecb5b"
branch_labels = None
depends_on = None

#: The streak's events for one account: unreachable dials since Telegram last answered it.
_EVENTS = (
    "FROM audit_events a "
    "WHERE a.action = 'account.verify_unreachable' "
    "AND a.entity_id = accounts.phone "
    "AND (accounts.last_verified_at IS NULL OR a.at > accounts.last_verified_at)"
)

#: One statement, so a test or a rehearsal can run the very text the upgrade runs.
BACKFILL = f"""
UPDATE accounts SET
    unreachable_since = coalesce((SELECT min(a.at) {_EVENTS}), accounts.imported_at),
    unreachable_attempts = (SELECT count(*) {_EVENTS}),
    unreachable_last_at = (SELECT max(a.at) {_EVENTS})
WHERE verify_result = 'unreachable' AND deleted_at IS NULL AND availability != 'sold'
"""


def upgrade() -> None:
    with op.batch_alter_table("accounts", schema=None) as batch:
        batch.add_column(
            sa.Column(
                "unreachable_since", app.server.infra.db.UtcDateTime(length=32), nullable=True
            )
        )
        batch.add_column(
            sa.Column("unreachable_attempts", sa.Integer(), nullable=False, server_default="0")
        )
        batch.add_column(
            sa.Column(
                "unreachable_last_at", app.server.infra.db.UtcDateTime(length=32), nullable=True
            )
        )
    op.get_bind().exec_driver_sql(BACKFILL)


def downgrade() -> None:
    with op.batch_alter_table("accounts", schema=None) as batch:
        batch.drop_column("unreachable_last_at")
        batch.drop_column("unreachable_attempts")
        batch.drop_column("unreachable_since")
