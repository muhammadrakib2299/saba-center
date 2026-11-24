"""accounts: what the worker accepted, its files kept encrypted

Revision ID: h006
Revises: h005
Create Date: 2026-11-24 17:00:00

H-21, H-22 (D189, D223). `accounts` -- an account the worker took from a client's batch: whose
it is, which batch and file it came from, its country and the last digits of its number. The
number itself is only sealed (under a key derived from the master key) and found by its blind
index -- an HMAC under a key of its own, unique across every client, so a duplicate is refused by
the database itself without anybody reading another client's numbers. Its files are kept
encrypted under a data key of their own, stored wrapped by the master key, which is not here.

Row-level security, enabled and forced, with h001's two policies: a client sees its own
accounts, staff all of them. The team's reach (leases) is H-30's.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "h006"
down_revision: str | None = "h005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "accounts",
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("country", sa.String(length=2), nullable=True),
        sa.Column("phone_tail", sa.String(length=4), nullable=False),
        sa.Column("phone_sealed", sa.String(length=200), nullable=False),
        sa.Column("blind_index", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=16), server_default="available", nullable=False),
        sa.Column("storage_key", sa.String(length=200), nullable=False),
        sa.Column("wrapped_key", sa.String(length=200), nullable=False),
        sa.Column("master_key_id", sa.String(length=16), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "state in ('available', 'quarantined', 'leased', 'review', 'done', 'gone')",
            name=op.f("ck_accounts_state_is_known"),
        ),
        sa.CheckConstraint(
            "country is null or country ~ '^[A-Z]{2}$'", name=op.f("ck_accounts_country_is_a_code")
        ),
        sa.CheckConstraint("phone_tail ~ '^[0-9]{1,4}$'", name=op.f("ck_accounts_tail_is_digits")),
        sa.CheckConstraint(
            "blind_index ~ '^[0-9a-f]{64}$'", name=op.f("ck_accounts_blind_index_is_an_hmac")
        ),
        sa.ForeignKeyConstraint(
            ["batch_id"],
            ["intake_batches.batch_id"],
            name=op.f("fk_accounts_batch_id"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.tenant_id"],
            name=op.f("fk_accounts_tenant_id"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("account_id", name=op.f("pk_accounts")),
    )
    op.create_index(op.f("ix_accounts_blind_index"), "accounts", ["blind_index"], unique=True)
    op.create_index(
        op.f("ix_accounts_tenant_id_created_at"),
        "accounts",
        ["tenant_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_accounts_state_country"), "accounts", ["state", "country"], unique=False
    )
    op.create_index(op.f("ix_accounts_batch_id"), "accounts", ["batch_id"], unique=False)

    op.execute("alter table accounts enable row level security")
    op.execute("alter table accounts force row level security")
    op.execute(
        "create policy tenant_own_rows on accounts "
        "using (tenant_id = saba_current_tenant()) with check (tenant_id = saba_current_tenant())"
    )
    op.execute(
        "create policy staff_all_rows on accounts "
        "using (saba_is_staff()) with check (saba_is_staff())"
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_accounts_batch_id"), table_name="accounts")
    op.drop_index(op.f("ix_accounts_state_country"), table_name="accounts")
    op.drop_index(op.f("ix_accounts_tenant_id_created_at"), table_name="accounts")
    op.drop_index(op.f("ix_accounts_blind_index"), table_name="accounts")
    op.drop_table("accounts")  # its policies go with it
