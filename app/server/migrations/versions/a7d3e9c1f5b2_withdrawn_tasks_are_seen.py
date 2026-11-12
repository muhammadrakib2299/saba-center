"""Tasks taken out of the queue on purpose are marked as seen.

Six places withdrew a task — *Cancel* on an import, *Stop importing*, a cancelled chat scan, a
deleted account, a closed hand-sale, the health checks switched off at startup — and each wrote
``dead`` with a sentence and nothing else. The bell's *"background work gave up"* counts dead
rows nobody has acknowledged, so the operator's own Cancel read as a failure, for ever.

The code now goes through ``Task.withdraw``, which sets ``acknowledged_at``. The rows already
in the table are known by those same sentences, written by the code and by nothing else; they
are marked as seen **when they were withdrawn** (``updated_at``), not when the app was updated.
A dead task with any other sentence did give up, and is left for a person.

Revision ID: a7d3e9c1f5b2
Revises: e1f6a9c3b7d2
Create Date: 2026-11-12
"""

from __future__ import annotations

from alembic import op
from sqlalchemy import bindparam, text

revision: str = "a7d3e9c1f5b2"
down_revision: str | None = "e1f6a9c3b7d2"
branch_labels = None
depends_on = None

#: Every sentence a withdrawal has written. Copied, not imported: a migration must say what
#: it did on the day it was written, whatever the code says later.
WITHDRAWN = (
    "cancelled by operator",
    "stopped by the operator",
    "account deleted",
    "the hand-sale was closed before the code was needed",
    "Automated background health check disabled; operator handles manually from UI.",
)


def upgrade() -> None:
    op.get_bind().execute(
        text(
            "UPDATE tasks SET acknowledged_at = updated_at "
            "WHERE state = 'dead' AND acknowledged_at IS NULL AND last_error IN :sentences"
        ).bindparams(bindparam("sentences", expanding=True)),
        {"sentences": list(WITHDRAWN)},
    )


def downgrade() -> None:
    # Nothing to undo that can be told apart: a row marked here and a row a person dismissed
    # by hand read the same, and un-dismissing the second would be a lie.
    pass
