"""an attempt superseded by nothing is reopened

`e9c4d7f21a58` aborted every waiting settlement attempt that a later offer had finished — and,
as first written, one that nothing had finished: its `EXISTS` ran over an aggregate subquery,
which always yields a row, so `+447581858715` (a sign-out that timed out, then a spam refusal
from the buyer) was filed as *superseded by offer #* nobody. The operator's app had already
applied that version by the time the rehearsal on a copy of the database caught it.

The wrongly filed rows are exactly the ones whose `error_detail` names no successor. They go
back to *needs attention* with their original code, and the record pass then closes them for
the right reason (`buyer.refused_after_handover`, **D62**) — or a person does.

Revision ID: f3a8b2c9d4e1
Revises: e9c4d7f21a58
Create Date: 2026-09-06 03:20:00.000000
"""

from __future__ import annotations

from alembic import op

revision: str = "f3a8b2c9d4e1"
down_revision: str | None = "e9c4d7f21a58"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.get_bind().exec_driver_sql(
        "UPDATE offers SET state = 'needs_attention', stage = 'signing_out', "
        "error_code = 'settlement.logout_failed', settled_at = NULL "
        "WHERE error_code = 'offer.superseded' AND error_detail IS NULL AND signed_out = 0"
    )


def downgrade() -> None:
    """Nothing to restore: the prior state was the mistake."""
