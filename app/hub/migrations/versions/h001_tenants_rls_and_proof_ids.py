"""tenants with row-level security, and the shared proof ids

Revision ID: h001
Revises:
Create Date: 2026-11-20 16:40:00

The hub's first tables (H-10; D182, D188, D193).

- `saba_current_tenant()` and `saba_is_staff()`: what a transaction says it is, read from the
  transaction-local settings `saba.tenant_id` and `saba.staff` (`app/hub/db.py`). Every policy
  on every client's table is written with these two, so the rule is in one place.
- `tenants`: one row per client. Row-level security on and **forced** (its owner is held to it
  too), with two policies: a tenant's transaction sees and writes its own row only; a staff
  transaction sees every row. A transaction that says neither sees none. Every later table that
  holds a client's rows gets the same two policies on its `tenant_id`.
- `proof_ids`: the DPoP proof ids seen lately (H-11), shared by every hub process. Not a
  client's data, so no row-level security.

The role the hub connects as is granted its rights by the deployment (H-15), never here: it must
own nothing it is limited by, and be neither a superuser nor `BYPASSRLS`.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "h001"
down_revision: str | None = None
branch_labels = None
depends_on = None

_TENANT_POLICY = "tenant_id = saba_current_tenant()"


def upgrade() -> None:
    op.execute(
        """
        create function saba_current_tenant() returns uuid
            language sql stable
            as $$ select nullif(current_setting('saba.tenant_id', true), '')::uuid $$
        """
    )
    op.execute(
        """
        create function saba_is_staff() returns boolean
            language sql stable
            as $$ select coalesce(current_setting('saba.staff', true), '') = 'on' $$
        """
    )

    op.create_table(
        "tenants",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="active", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status in ('active', 'suspended')", name=op.f("ck_tenants_status_is_known")
        ),
        sa.PrimaryKeyConstraint("tenant_id", name=op.f("pk_tenants")),
    )
    op.execute("alter table tenants enable row level security")
    op.execute("alter table tenants force row level security")
    op.execute(
        f"create policy tenant_own_rows on tenants "
        f"using ({_TENANT_POLICY}) with check ({_TENANT_POLICY})"
    )
    op.execute(
        "create policy staff_all_rows on tenants "
        "using (saba_is_staff()) with check (saba_is_staff())"
    )

    op.create_table(
        "proof_ids",
        sa.Column("jti", sa.String(length=128), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "char_length(jti) between 16 and 128", name=op.f("ck_proof_ids_jti_is_an_id")
        ),
        sa.PrimaryKeyConstraint("jti", name=op.f("pk_proof_ids")),
    )
    op.create_index(op.f("ix_proof_ids_expires_at"), "proof_ids", ["expires_at"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_proof_ids_expires_at"), table_name="proof_ids")
    op.drop_table("proof_ids")
    op.drop_table("tenants")  # its policies go with it
    op.execute("drop function saba_is_staff()")
    op.execute("drop function saba_current_tenant()")
