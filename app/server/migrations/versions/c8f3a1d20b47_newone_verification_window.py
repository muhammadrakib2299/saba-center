"""NewOne verifies 24 hours after the sale, flat.

``verification_seconds`` was null for NewOne, and null is not "unknown" to the rest of the
app — it means no deadline. So a NewOne sale had nothing to be late against: no countdown,
nothing in "money not yet confirmed", and nothing that could ever chase it.

Stated by the operator on 2026-08-28: *"NewOne always takes 24 hours for number
verification, it is fixed from selling time"*. Unlike TG GET's window it does not vary by
country, and unlike TG-Lion's it is not printed on a receipt the parser can capture, so it
is seeded rather than observed.

Applied only where the value is still null, so an operator edit is never overwritten.

Revision ID: c8f3a1d20b47
Revises: b5e2a1c8f3d7
Create Date: 2026-08-28 20:40:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "c8f3a1d20b47"
down_revision: str | None = "b5e2a1c8f3d7"
branch_labels = None
depends_on = None

WINDOW_SECONDS = 24 * 3600


def upgrade() -> None:
    op.execute(
        sa.text(
            "UPDATE buyers SET verification_seconds = :seconds "
            "WHERE key = 'newone' AND verification_seconds IS NULL"
        ).bindparams(seconds=WINDOW_SECONDS)
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "UPDATE buyers SET verification_seconds = NULL "
            "WHERE key = 'newone' AND verification_seconds = :seconds"
        ).bindparams(seconds=WINDOW_SECONDS)
    )
