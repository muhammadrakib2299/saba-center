"""intake: the batches clients send, and their files

Revision ID: h005
Revises: h004
Create Date: 2026-11-24 15:00:00

H-20 (D189, the spec's 6.2). `intake_batches` -- one delivery of account files from a client's
program: its own batch id, its tenant, installation and person, how many files and bytes it
promised, the hash of its manifest (the same batch id with another manifest is refused), its
state, and how its accounts came out. `intake_files` -- each file of a batch as the manifest
promised it (an opaque name, a size, a SHA-256) and as it arrived (bytes received, state).

Both under row-level security, enabled and forced, with h001's two policies: a client's
transaction sees its own rows, staff every tenant's. No team policy: a team's program sends no
batch. The hub's role may not delete either (`app/hub/grants.py`).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "h005"
down_revision: str | None = "h004"
branch_labels = None
depends_on = None

_TABLES = ("intake_batches", "intake_files")


def upgrade() -> None:
    op.create_table(
        "intake_batches",
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("installation_id", sa.String(length=64), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("state", sa.String(length=16), server_default="open", nullable=False),
        sa.Column("note", sa.String(length=200), nullable=True),
        sa.Column("file_count", sa.Integer(), nullable=False),
        sa.Column("total_bytes", sa.BigInteger(), nullable=False),
        sa.Column("manifest_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("committed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("accepted", sa.Integer(), server_default="0", nullable=False),
        sa.Column("duplicate", sa.Integer(), server_default="0", nullable=False),
        sa.Column("rejected", sa.Integer(), server_default="0", nullable=False),
        sa.Column("quarantined", sa.Integer(), server_default="0", nullable=False),
        sa.Column("error", sa.String(length=200), nullable=True),
        sa.CheckConstraint(
            "state in ('open', 'received', 'processing', 'done', 'failed')",
            name=op.f("ck_intake_batches_state_is_known"),
        ),
        sa.CheckConstraint(
            "file_count between 1 and 100000", name=op.f("ck_intake_batches_file_count_is_bounded")
        ),
        sa.CheckConstraint(
            "total_bytes >= 0", name=op.f("ck_intake_batches_total_bytes_is_a_size")
        ),
        sa.CheckConstraint(
            "accepted >= 0 and duplicate >= 0 and rejected >= 0 and quarantined >= 0",
            name=op.f("ck_intake_batches_counts_are_counts"),
        ),
        sa.CheckConstraint(
            "manifest_hash ~ '^[0-9a-f]{64}$'",
            name=op.f("ck_intake_batches_manifest_hash_is_sha256"),
        ),
        sa.CheckConstraint(
            "(state = 'open') = (committed_at is null)",
            name=op.f("ck_intake_batches_committed_once_it_is_not_open"),
        ),
        sa.ForeignKeyConstraint(
            ["installation_id"],
            ["installations.installation_id"],
            name=op.f("fk_intake_batches_installation_id"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.tenant_id"],
            name=op.f("fk_intake_batches_tenant_id"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("batch_id", name=op.f("pk_intake_batches")),
    )
    op.create_index(
        op.f("ix_intake_batches_tenant_id_created_at"),
        "intake_batches",
        ["tenant_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_intake_batches_installation_id_state"),
        "intake_batches",
        ["installation_id", "state"],
        unique=False,
    )
    op.create_index(
        op.f("ix_intake_batches_state_committed_at"),
        "intake_batches",
        ["state", "committed_at"],
        unique=False,
    )
    op.create_table(
        "intake_files",
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("received", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("state", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("reason", sa.String(length=200), nullable=True),
        sa.Column("storage_key", sa.String(length=200), nullable=True),
        sa.CheckConstraint(
            "state in ('pending', 'received', 'accepted', 'duplicate', 'rejected', 'quarantined')",
            name=op.f("ck_intake_files_state_is_known"),
        ),
        sa.CheckConstraint("position >= 0", name=op.f("ck_intake_files_position_counts_from_zero")),
        sa.CheckConstraint(
            "size >= 0 and received >= 0 and received <= size",
            name=op.f("ck_intake_files_sizes_hold"),
        ),
        sa.CheckConstraint(
            "sha256 ~ '^[0-9a-f]{64}$'", name=op.f("ck_intake_files_sha256_is_sha256")
        ),
        sa.CheckConstraint(
            "name ~ '^[A-Za-z0-9._-]{1,128}$'", name=op.f("ck_intake_files_name_is_plain")
        ),
        sa.ForeignKeyConstraint(
            ["batch_id"],
            ["intake_batches.batch_id"],
            name=op.f("fk_intake_files_batch_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("batch_id", "position", name=op.f("pk_intake_files")),
    )
    op.create_index(op.f("ix_intake_files_tenant_id"), "intake_files", ["tenant_id"], unique=False)
    op.create_index(
        op.f("ix_intake_files_batch_id_state"), "intake_files", ["batch_id", "state"], unique=False
    )

    for table in _TABLES:
        op.execute(f"alter table {table} enable row level security")
        op.execute(f"alter table {table} force row level security")
        op.execute(
            f"create policy tenant_own_rows on {table} "
            "using (tenant_id = saba_current_tenant()) with check (tenant_id = saba_current_tenant())"
        )
        op.execute(
            f"create policy staff_all_rows on {table} "
            "using (saba_is_staff()) with check (saba_is_staff())"
        )


def downgrade() -> None:
    op.drop_index(op.f("ix_intake_files_batch_id_state"), table_name="intake_files")
    op.drop_index(op.f("ix_intake_files_tenant_id"), table_name="intake_files")
    op.drop_table("intake_files")  # its policies go with it
    op.drop_index(op.f("ix_intake_batches_state_committed_at"), table_name="intake_batches")
    op.drop_index(op.f("ix_intake_batches_installation_id_state"), table_name="intake_batches")
    op.drop_index(op.f("ix_intake_batches_tenant_id_created_at"), table_name="intake_batches")
    op.drop_table("intake_batches")
