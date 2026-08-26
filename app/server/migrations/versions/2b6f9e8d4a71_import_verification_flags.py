"""Record what the operator asked each import to do after the copy.

``verify_after`` and ``check_proxies`` used to live only in the worker task payload, so
once the task was done the facts were gone — and ``scan_status`` had to *infer* whether
verification had been skipped from the absence of tasks. The inference was wrong the
moment a scan was never queued (or queued by a later, unrelated action). The operator's
intent is now a fact on the import row itself.

Revision ID: 2b6f9e8d4a71
Revises: c1d7e4a90f56
Create Date: 2026-08-27
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "2b6f9e8d4a71"
down_revision: str | None = "c1d7e4a90f56"
branch_labels: tuple = ()


def upgrade() -> None:
    op.add_column(
        "imports",
        sa.Column("verify_after", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column(
        "imports",
        sa.Column("check_proxies", sa.Boolean(), nullable=False, server_default=sa.true()),
    )


def downgrade() -> None:
    op.drop_column("imports", "check_proxies")
    op.drop_column("imports", "verify_after")
