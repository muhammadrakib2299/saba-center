"""Cross-computer offer marks cache and offer reporting timestamp (todo §29).

``offers.hub_reported_at``: when a spent offer was reported to the hub so other computers know
which buyers already saw the number. ``hub_offer_marks``: cached marks returned by the hub for
other computers' offers/sales, read locally during preview, readiness, and pre-flight without
doing network I/O inside a database session.

Revision ID: a8c4e9f1b2d3
Revises: f7b4c0d3e5a2
Create Date: 2026-11-29 09:05:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import app.server.infra.db  # custom UtcDateTime type

revision: str = "a8c4e9f1b2d3"
down_revision: str | None = "f7b4c0d3e5a2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("offers", schema=None) as batch:
        batch.add_column(
            sa.Column("hub_reported_at", app.server.infra.db.UtcDateTime(length=32), nullable=True)
        )

    op.create_table(
        "hub_offer_marks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("phone", sa.String(length=32), nullable=False),
        sa.Column("buyer_peer", sa.BigInteger(), nullable=False),
        sa.Column("buyer_key", sa.String(length=64), nullable=False),
        sa.Column("buyer_name", sa.String(length=128), nullable=False),
        sa.Column("installation_id", sa.String(length=64), nullable=False),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.Column("checked_at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "phone",
            "buyer_peer",
            "installation_id",
            name="uq_hub_offer_marks_phone_buyer_inst",
        ),
    )
    with op.batch_alter_table("hub_offer_marks", schema=None) as batch:
        batch.create_index(batch.f("ix_hub_offer_marks_phone"), ["phone"], unique=False)
        batch.create_index("ix_hub_offer_marks_phone_buyer", ["phone", "buyer_peer"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("hub_offer_marks", schema=None) as batch:
        batch.drop_index("ix_hub_offer_marks_phone_buyer")
        batch.drop_index(batch.f("ix_hub_offer_marks_phone"))
    op.drop_table("hub_offer_marks")

    with op.batch_alter_table("offers", schema=None) as batch:
        batch.drop_column("hub_reported_at")
