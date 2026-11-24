"""limits per client, and alerts

Revision ID: h007
Revises: h006
Create Date: 2026-11-24 19:00:00

H-24 (the spec's 6.2, step 7). `tenants.limits` -- a client's own limits over the hub's
defaults (files and bytes per batch, batches a day per client and per computer, batches open
at once), only what staff changed. `alerts` -- what staff should know: today a limit that
refused a client; later the monitoring's (H-40).

`alerts` under row-level security, enabled and forced: staff read and mark every alert; a
client's transaction may only **insert** one about itself (the limit that refused it) and read
none. Its id is an identity column: inserting needs the table's right alone, no sequence's.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "h007"
down_revision: str | None = "h006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tenants",
        sa.Column(
            "limits",
            sa.dialects.postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        op.f("ck_tenants_limits_is_an_object"), "tenants", "jsonb_typeof(limits) = 'object'"
    )
    op.create_table(
        "alerts",
        sa.Column("alert_id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=True),
        sa.Column("installation_id", sa.String(length=64), nullable=True),
        sa.Column("message", sa.String(length=300), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("seen_by", sa.String(length=64), nullable=True),
        sa.CheckConstraint(
            "kind ~ '^[a-z][a-z0-9_.]{1,31}$'", name=op.f("ck_alerts_kind_is_a_key")
        ),
        sa.CheckConstraint(
            "(seen_at is null) = (seen_by is null)", name=op.f("ck_alerts_seen_has_a_who")
        ),
        sa.PrimaryKeyConstraint("alert_id", name=op.f("pk_alerts")),
    )
    op.create_index(
        op.f("ix_alerts_seen_at_created_at"), "alerts", ["seen_at", "created_at"], unique=False
    )
    op.create_index(
        op.f("ix_alerts_tenant_id_created_at"), "alerts", ["tenant_id", "created_at"], unique=False
    )
    op.execute("alter table alerts enable row level security")
    op.execute("alter table alerts force row level security")
    op.execute(
        "create policy staff_all_rows on alerts using (saba_is_staff()) with check (saba_is_staff())"
    )
    op.execute(
        "create policy tenant_raises_its_own on alerts for insert "
        "with check (tenant_id = saba_current_tenant())"
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_alerts_tenant_id_created_at"), table_name="alerts")
    op.drop_index(op.f("ix_alerts_seen_at_created_at"), table_name="alerts")
    op.drop_table("alerts")  # its policies go with it
    op.drop_constraint(op.f("ck_tenants_limits_is_an_object"), "tenants", type_="check")
    op.drop_column("tenants", "limits")
