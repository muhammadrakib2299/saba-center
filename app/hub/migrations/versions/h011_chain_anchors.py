"""the event log's daily anchors

Revision ID: h011
Revises: h010
Create Date: 2026-11-25 02:00:00

H-41 (D192). `chain_anchors` -- for each UTC day, the log's head at its end: the last entry's
place in the chain and its hash. Written once a day by the worker, never changed: the hub's role
may read and add rows here and nothing else. A history rewritten after an anchor no longer ends
at the anchored hash; center copies each anchor away from the hub (and, if the owner set one,
to a place off the server), so the rewrite shows even if the hub's database were rewritten whole.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "h011"
down_revision: str | None = "h010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "chain_anchors",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("chain_seq", sa.BigInteger(), nullable=False),
        sa.Column("chain_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "made_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("chain_seq >= 0", name=op.f("ck_chain_anchors_seq_is_a_place")),
        sa.CheckConstraint(
            "chain_hash ~ '^[0-9a-f]{64}$'", name=op.f("ck_chain_anchors_hash_is_sha256")
        ),
        sa.PrimaryKeyConstraint("day", name=op.f("pk_chain_anchors")),
    )


def downgrade() -> None:
    op.drop_table("chain_anchors")
