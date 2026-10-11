"""Permanent Account Archive Database and Automated 7-Day Cleanup tables.

Preserves complete historical research data (identity, checksums, encrypted original files,
lifecycle transitions, diagnostics, import batches, sales, buyer details, confirmed payments)
even after the physical account folders in data/vault/accounts/ are removed.
Records auditable cleanup jobs and per-account decision logs.

Revision ID: a8e4c1f92b70
Revises: e7a3c9f15b20
Create Date: 2026-10-11
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import app.server.infra.db  # custom UtcDateTime type

revision: str = "a8e4c1f92b70"
down_revision: str | None = "e7a3c9f15b20"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. account_archives
    op.create_table(
        "account_archives",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("phone", sa.String(length=20), nullable=False),
        sa.Column("telegram_user_id", sa.BigInteger(), nullable=True),
        sa.Column("country_iso", sa.String(length=2), nullable=True),
        sa.Column("dial_code", sa.String(length=8), nullable=True),
        sa.Column("country_source", sa.String(length=20), nullable=True),
        sa.Column("first_name", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("last_name", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("username", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("reg_provider", sa.String(length=80), nullable=True),
        sa.Column("reg_outcome", sa.String(length=32), nullable=True),
        sa.Column("register_time", app.server.infra.db.UtcDateTime(length=32), nullable=True),
        sa.Column("device_fingerprint", sa.JSON(), nullable=False),
        sa.Column("sidecar_metadata", sa.JSON(), nullable=False),
        sa.Column("cost_cents", sa.Integer(), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="USD"),
        sa.Column("import_id", sa.Integer(), nullable=True),
        sa.Column("import_source_path", sa.Text(), nullable=True),
        sa.Column("imported_at", app.server.infra.db.UtcDateTime(length=32), nullable=True),
        sa.Column("import_history", sa.JSON(), nullable=False),
        sa.Column("lifecycle_history", sa.JSON(), nullable=False),
        sa.Column("diagnostics", sa.JSON(), nullable=False),
        sa.Column("sale_id", sa.Integer(), nullable=True),
        sa.Column("buyer_id", sa.Integer(), nullable=True),
        sa.Column("buyer_name", sa.String(length=120), nullable=True),
        sa.Column("price_cents", sa.Integer(), nullable=True),
        sa.Column("quoted_price_cents", sa.Integer(), nullable=True),
        sa.Column("price_source", sa.String(length=20), nullable=True),
        sa.Column("raw_price_line", sa.Text(), nullable=True),
        sa.Column("sold_at", app.server.infra.db.UtcDateTime(length=32), nullable=True),
        sa.Column("payment_verified_at", app.server.infra.db.UtcDateTime(length=32), nullable=True),
        sa.Column("sale_adjustments_cents", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("net_proceeds_cents", sa.Integer(), nullable=True),
        sa.Column("offers_summary", sa.JSON(), nullable=False),
        sa.Column("cleanup_status", sa.String(length=24), nullable=False, server_default="archived"),
        sa.Column("folder_cleaned_at", app.server.infra.db.UtcDateTime(length=32), nullable=True),
        sa.Column("cleanup_job_id", sa.Integer(), nullable=True),
        sa.Column("created_at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.Column("updated_at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.ForeignKeyConstraint(["import_id"], ["imports.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["sale_id"], ["sales.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["buyer_id"], ["buyers.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("phone", name="uq_account_archives_phone"),
    )
    with op.batch_alter_table("account_archives", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_account_archives_phone"), ["phone"], unique=True)
        batch_op.create_index(batch_op.f("ix_account_archives_telegram_user_id"), ["telegram_user_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_account_archives_country_iso"), ["country_iso"], unique=False)
        batch_op.create_index(batch_op.f("ix_account_archives_import_id"), ["import_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_account_archives_sale_id"), ["sale_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_account_archives_buyer_id"), ["buyer_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_account_archives_sold_at"), ["sold_at"], unique=False)
        batch_op.create_index(batch_op.f("ix_account_archives_payment_verified_at"), ["payment_verified_at"], unique=False)
        batch_op.create_index(batch_op.f("ix_account_archives_cleanup_status"), ["cleanup_status"], unique=False)

    # 2. archive_files
    op.create_table(
        "archive_files",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("archive_id", sa.Integer(), nullable=False),
        sa.Column("phone", sa.String(length=20), nullable=False),
        sa.Column("filename", sa.String(length=80), nullable=False),
        sa.Column("file_size_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sha256_checksum", sa.String(length=64), nullable=False),
        sa.Column("is_encrypted", sa.Boolean(), nullable=False, server_default="1"),
        sa.Column("encrypted_payload", sa.LargeBinary(), nullable=True),
        sa.Column("archived_at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.ForeignKeyConstraint(["archive_id"], ["account_archives.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("archive_files", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_archive_files_archive_id"), ["archive_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_archive_files_phone"), ["phone"], unique=False)
        batch_op.create_index(batch_op.f("ix_archive_files_sha256_checksum"), ["sha256_checksum"], unique=False)

    # 3. cleanup_jobs
    op.create_table(
        "cleanup_jobs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("job_type", sa.String(length=32), nullable=False, server_default="scheduled_7day"),
        sa.Column("dry_run", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("started_at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.Column("finished_at", app.server.infra.db.UtcDateTime(length=32), nullable=True),
        sa.Column("accounts_scanned", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("accounts_eligible", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("accounts_cleaned", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("accounts_skipped", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("accounts_failed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reclaimed_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("error_summary", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("cleanup_jobs", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_cleanup_jobs_started_at"), ["started_at"], unique=False)
        batch_op.create_index(batch_op.f("ix_cleanup_jobs_job_type"), ["job_type"], unique=False)

    # 4. cleanup_logs
    op.create_table(
        "cleanup_logs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("job_id", sa.Integer(), nullable=False),
        sa.Column("phone", sa.String(length=20), nullable=False),
        sa.Column("decision", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("sale_id", sa.Integer(), nullable=True),
        sa.Column("sold_at", app.server.infra.db.UtcDateTime(length=32), nullable=True),
        sa.Column("payment_verified_at", app.server.infra.db.UtcDateTime(length=32), nullable=True),
        sa.Column("archive_verified", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("files_removed", sa.JSON(), nullable=False),
        sa.Column("created_at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.ForeignKeyConstraint(["job_id"], ["cleanup_jobs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("cleanup_logs", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_cleanup_logs_job_id"), ["job_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_cleanup_logs_phone"), ["phone"], unique=False)
        batch_op.create_index(batch_op.f("ix_cleanup_logs_decision"), ["decision"], unique=False)
        batch_op.create_index(batch_op.f("ix_cleanup_logs_created_at"), ["created_at"], unique=False)


def downgrade() -> None:
    op.drop_table("cleanup_logs")
    op.drop_table("cleanup_jobs")
    op.drop_table("archive_files")
    op.drop_table("account_archives")
