"""the kill switch

Revision ID: h010
Revises: h009
Create Date: 2026-11-25 01:00:00

H-33 (the spec's 6.7). `hub_flags` -- switches staff throw at the hub, each with who threw it,
when and why. Today one: `fleet_stopped`, which has the door refuse every program until it is
turned off again. Stopping one computer or one client's computers needs no table of its own: it
is recorded as the website's revocations are (`revocations`, `installations.state`), with the
reason `stopped_at_the_hub`.

Not under row-level security: no tenant's data, read by the door for every program and written
by staff alone through `hub-staff`.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "h010"
down_revision: str | None = "h009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "hub_flags",
        sa.Column("name", sa.String(length=32), nullable=False),
        sa.Column("is_on", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("reason", sa.String(length=300), nullable=True),
        sa.Column("set_by", sa.String(length=64), nullable=True),
        sa.Column(
            "set_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "name ~ '^[a-z][a-z0-9_]{1,31}$'", name=op.f("ck_hub_flags_name_is_a_key")
        ),
        sa.PrimaryKeyConstraint("name", name=op.f("pk_hub_flags")),
    )


def downgrade() -> None:
    op.drop_table("hub_flags")
