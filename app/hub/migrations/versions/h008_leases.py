"""assignments and leases

Revision ID: h008
Revises: h007
Create Date: 2026-11-24 21:00:00

H-30 (D190, the spec's 6.4). An account is **assigned** by staff to one of the team's
installations (`accounts.assigned_installation`, when and by whom), and worked under a **lease**:
one holder (the installation, its member and the session that asked), an expiry renewed by the
heartbeat, and a **fencing number** that grows with every lease -- an identity column, so a
number is never given twice and inserting needs the table's right alone. The database refuses a
second live lease on an account (a partial unique index), whatever the code asks.

A lease ends *released* (the account is free again), *completed* (the work was done, the account
`done` or `gone`), *expired* (its holder went silent: the account goes to **review**, its session
may have been used) or *revoked* (its installation or session was revoked: review too).
`accounts.review_reason` says why an account is in review.

`leases` under row-level security, enabled and forced, with h001's two policies: a client sees
the leases on its own accounts, staff all of them. The team reaches its leases through the hub's
own functions, which ask as staff and name the installation in every statement (H-30).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "h008"
down_revision: str | None = "h007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("accounts", sa.Column("assigned_installation", sa.String(length=64)))
    op.add_column("accounts", sa.Column("assigned_at", sa.DateTime(timezone=True)))
    op.add_column("accounts", sa.Column("assigned_by", sa.String(length=64)))
    op.add_column("accounts", sa.Column("review_reason", sa.String(length=200)))
    op.add_column("accounts", sa.Column("state_changed_at", sa.DateTime(timezone=True)))
    op.create_check_constraint(
        op.f("ck_accounts_assignment_says_when_and_who"),
        "accounts",
        "(assigned_installation is null) = (assigned_at is null) "
        "and (assigned_installation is null) = (assigned_by is null)",
    )
    op.create_index(
        op.f("ix_accounts_assigned_installation_state"),
        "accounts",
        ["assigned_installation", "state"],
        unique=False,
    )

    op.create_table(
        "leases",
        sa.Column("lease_id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("installation_id", sa.String(length=64), nullable=False),
        sa.Column("member_id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("fencing", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("state", sa.String(length=16), server_default="active", nullable=False),
        sa.Column(
            "granted_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("renewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("end_reason", sa.String(length=48), nullable=True),
        sa.Column("outcome", sa.String(length=16), nullable=True),
        sa.CheckConstraint(
            "state in ('active', 'released', 'completed', 'expired', 'revoked')",
            name=op.f("ck_leases_state_is_known"),
        ),
        sa.CheckConstraint(
            "(state = 'active') = (ended_at is null)", name=op.f("ck_leases_ended_says_when")
        ),
        sa.CheckConstraint(
            "outcome is null or outcome in ('done', 'gone')",
            name=op.f("ck_leases_outcome_is_known"),
        ),
        sa.CheckConstraint("expires_at > granted_at", name=op.f("ck_leases_expires_after_grant")),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["accounts.account_id"],
            name=op.f("fk_leases_account_id"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.tenant_id"],
            name=op.f("fk_leases_tenant_id"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("lease_id", name=op.f("pk_leases")),
    )
    op.create_index(op.f("ix_leases_fencing"), "leases", ["fencing"], unique=True)
    op.create_index(
        "ix_leases_one_live_per_account",
        "leases",
        ["account_id"],
        unique=True,
        postgresql_where=sa.text("state = 'active'"),
    )
    op.create_index(
        op.f("ix_leases_installation_id_state"),
        "leases",
        ["installation_id", "state"],
        unique=False,
    )
    op.create_index(
        op.f("ix_leases_state_expires_at"), "leases", ["state", "expires_at"], unique=False
    )
    op.create_index(
        op.f("ix_leases_session_id_state"), "leases", ["session_id", "state"], unique=False
    )

    op.execute("alter table leases enable row level security")
    op.execute("alter table leases force row level security")
    op.execute(
        "create policy tenant_own_rows on leases "
        "using (tenant_id = saba_current_tenant()) with check (tenant_id = saba_current_tenant())"
    )
    op.execute(
        "create policy staff_all_rows on leases "
        "using (saba_is_staff()) with check (saba_is_staff())"
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_leases_session_id_state"), table_name="leases")
    op.drop_index(op.f("ix_leases_state_expires_at"), table_name="leases")
    op.drop_index(op.f("ix_leases_installation_id_state"), table_name="leases")
    op.drop_index("ix_leases_one_live_per_account", table_name="leases")
    op.drop_index(op.f("ix_leases_fencing"), table_name="leases")
    op.drop_table("leases")  # its policies go with it
    op.drop_index(op.f("ix_accounts_assigned_installation_state"), table_name="accounts")
    op.drop_constraint(op.f("ck_accounts_assignment_says_when_and_who"), "accounts", type_="check")
    for column in (
        "state_changed_at",
        "review_reason",
        "assigned_by",
        "assigned_at",
        "assigned_installation",
    ):
        op.drop_column("accounts", column)
