"""scrub login codes that were stored in tasks.result

Until now the manual-sale reader returned the login code as its task result, and a handler's
return value becomes ``tasks.result`` — a JSON column, written to disk, served by
``GET /tasks/{id}``, and never purged by anything (``retention.purge_due`` shreds sold accounts'
*session files*, not tasks). So every login code ever read for a hand-sale was still sitting in
`app.db`, readable by anyone who could reach the API.

The reader no longer puts it there — the code is held in memory and revealed once through an
audited endpoint — but the codes already written have to go. The whole result blob is dropped
rather than surgically edited: what else it held (`source`, `waited_s`) is historical trivia, and
a JSON rewrite in SQLite is a worse bet than a NULL. The task rows themselves stay, so the record
that a code was read on some date survives, which is the part worth keeping.

Irreversible on purpose: `downgrade` cannot un-forget a secret, and would not want to.

Revision ID: c7d1e93a5b28
Revises: b6c4f9e207a1
Create Date: 2026-09-01
"""

from __future__ import annotations

from alembic import op

revision: str = "c7d1e93a5b28"
down_revision: str | None = "b6c4f9e207a1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE tasks SET result = NULL WHERE kind = 'read_login_code'")


def downgrade() -> None:
    """Nothing to restore. The codes are gone, which was the point."""
