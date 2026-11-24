"""files delivered to the holder

Revision ID: h009
Revises: h008
Create Date: 2026-11-24 23:00:00

H-31 (the spec's 6.4, step 4). A team installation registers a **delivery key** -- the public
half of an X25519 key it made, checked as its own by the proof every call carries -- and the
worker, which alone holds the master key, wraps each leased account's data key to it
(`leases.holder_key`): only that installation can open the file the hub then serves. The wrapped
key lives only while the lease does: a check refuses one on a lease that has ended, so every way
of ending a lease must take it away.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "h009"
down_revision: str | None = "h008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("installations", sa.Column("delivery_key", sa.String(length=64)))
    op.add_column("installations", sa.Column("delivery_key_at", sa.DateTime(timezone=True)))
    op.create_check_constraint(
        op.f("ck_installations_delivery_key_is_a_key"),
        "installations",
        "delivery_key is null or delivery_key ~ '^[A-Za-z0-9_-]{43}$'",
    )
    op.add_column("leases", sa.Column("holder_key", sa.Text()))
    op.add_column("leases", sa.Column("holder_key_at", sa.DateTime(timezone=True)))
    op.create_check_constraint(
        op.f("ck_leases_holder_key_only_while_live"),
        "leases",
        "holder_key is null or state = 'active'",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_leases_holder_key_only_while_live"), "leases", type_="check")
    op.drop_column("leases", "holder_key_at")
    op.drop_column("leases", "holder_key")
    op.drop_constraint(
        op.f("ck_installations_delivery_key_is_a_key"), "installations", type_="check"
    )
    op.drop_column("installations", "delivery_key_at")
    op.drop_column("installations", "delivery_key")
