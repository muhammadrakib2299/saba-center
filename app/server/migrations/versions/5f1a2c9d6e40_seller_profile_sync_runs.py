"""the operator's own accounts get a face, a role, and an observable sync

Three changes, so a connected account is managed like the inventory it sells and every
background pass is auditable from a screen instead of from the log:

* **``seller_accounts`` gains seven columns** mirroring what ``accounts`` already carries —
  ``role`` (prices · offers · both), ``has_photo``/``photo_at``, ``dialogs``/``dialogs_at``,
  ``last_error`` and ``cooldown_until``. State stays derived, never a second status column.
* **``sync_runs``** — one row per synchronisation pass: what it found, changed and failed.
* **The conversation scan serves sellers too.** ``conversation_scans`` and
  ``account_conversations`` gain a nullable ``seller_account_id``; ``account_id`` becomes
  nullable; a CHECK requires exactly one owner. The seller reuses the whole classification
  pipeline rather than a duplicate table.

Existing conversation rows all carry ``account_id`` and no ``seller_account_id``, so the new
CHECK — ``(account_id IS NOT NULL) + (seller_account_id IS NOT NULL) = 1`` — holds for them.

Revision ID: 5f1a2c9d6e40
Revises: 4d2b6f7c8e91
Create Date: 2026-08-27
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

import app.server.infra.db  # custom UtcDateTime type

revision: str = "5f1a2c9d6e40"
down_revision: str | None = "4d2b6f7c8e91"
branch_labels = None
depends_on = None

_ONE_OWNER = "(account_id IS NOT NULL) + (seller_account_id IS NOT NULL) = 1"


def upgrade() -> None:
    # -- seller_accounts: managed like the inventory it sells ------------------
    with op.batch_alter_table("seller_accounts", schema=None) as batch:
        batch.add_column(
            sa.Column(
                "role",
                sa.Enum(
                    "prices",
                    "offers",
                    "both",
                    name="seller_role",
                    native_enum=False,
                    length=32,
                ),
                nullable=False,
                server_default="both",
            )
        )
        batch.add_column(
            sa.Column("has_photo", sa.Boolean(), nullable=False, server_default=sa.text("0"))
        )
        batch.add_column(
            sa.Column("photo_at", app.server.infra.db.UtcDateTime(length=32), nullable=True)
        )
        batch.add_column(sa.Column("dialogs", sa.JSON(), nullable=True))
        batch.add_column(
            sa.Column("dialogs_at", app.server.infra.db.UtcDateTime(length=32), nullable=True)
        )
        batch.add_column(sa.Column("last_error", sa.Text(), nullable=True))
        batch.add_column(
            sa.Column("cooldown_until", app.server.infra.db.UtcDateTime(length=32), nullable=True)
        )
    op.execute("UPDATE seller_accounts SET dialogs = '{}' WHERE dialogs IS NULL")

    # -- sync_runs: every background pass, made observable --------------------
    op.create_table(
        "sync_runs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("target_type", sa.String(length=20), nullable=False, server_default=""),
        sa.Column("target_id", sa.String(length=64), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "running",
                "completed",
                "failed",
                name="sync_run_status",
                native_enum=False,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("started_at", app.server.infra.db.UtcDateTime(length=32), nullable=False),
        sa.Column("finished_at", app.server.infra.db.UtcDateTime(length=32), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("discovered", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("processed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("skipped", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("next_run_at", app.server.infra.db.UtcDateTime(length=32), nullable=True),
        sa.Column("task_id", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("sync_runs", schema=None) as batch:
        batch.create_index(batch.f("ix_sync_runs_kind"), ["kind"], unique=False)
        batch.create_index(batch.f("ix_sync_runs_status"), ["status"], unique=False)
        batch.create_index(batch.f("ix_sync_runs_started_at"), ["started_at"], unique=False)
        batch.create_index("ix_sync_runs_target", ["target_type", "target_id", "started_at"])

    # -- the conversation scan learns a second kind of owner ------------------
    with op.batch_alter_table("conversation_scans", schema=None) as batch:
        batch.add_column(sa.Column("seller_account_id", sa.Integer(), nullable=True))
        batch.alter_column("account_id", existing_type=sa.Integer(), nullable=True)
        batch.create_foreign_key(
            "fk_conversation_scans_seller_account_id",
            "seller_accounts",
            ["seller_account_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch.create_index(
            batch.f("ix_conversation_scans_seller_account_id"),
            ["seller_account_id"],
            unique=False,
        )
        batch.create_index(
            "ix_conversation_scans_seller_started", ["seller_account_id", "started_at"]
        )
        batch.create_check_constraint("ck_conversation_scans_one_owner", _ONE_OWNER)

    with op.batch_alter_table("account_conversations", schema=None) as batch:
        batch.add_column(sa.Column("seller_account_id", sa.Integer(), nullable=True))
        batch.alter_column("account_id", existing_type=sa.Integer(), nullable=True)
        batch.create_foreign_key(
            "fk_account_conversations_seller_account_id",
            "seller_accounts",
            ["seller_account_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch.create_index(
            batch.f("ix_account_conversations_seller_account_id"),
            ["seller_account_id"],
            unique=False,
        )
        batch.create_index(
            "ix_account_conversations_seller_type", ["seller_account_id", "conversation_type"]
        )
        batch.create_check_constraint("ck_account_conversations_one_owner", _ONE_OWNER)


def downgrade() -> None:
    with op.batch_alter_table("account_conversations", schema=None) as batch:
        batch.drop_constraint("ck_account_conversations_one_owner", type_="check")
        batch.drop_index("ix_account_conversations_seller_type")
        batch.drop_index(batch.f("ix_account_conversations_seller_account_id"))
        batch.drop_constraint("fk_account_conversations_seller_account_id", type_="foreignkey")
        batch.alter_column("account_id", existing_type=sa.Integer(), nullable=False)
        batch.drop_column("seller_account_id")

    with op.batch_alter_table("conversation_scans", schema=None) as batch:
        batch.drop_constraint("ck_conversation_scans_one_owner", type_="check")
        batch.drop_index("ix_conversation_scans_seller_started")
        batch.drop_index(batch.f("ix_conversation_scans_seller_account_id"))
        batch.drop_constraint("fk_conversation_scans_seller_account_id", type_="foreignkey")
        batch.alter_column("account_id", existing_type=sa.Integer(), nullable=False)
        batch.drop_column("seller_account_id")

    with op.batch_alter_table("sync_runs", schema=None) as batch:
        batch.drop_index("ix_sync_runs_target")
        batch.drop_index(batch.f("ix_sync_runs_started_at"))
        batch.drop_index(batch.f("ix_sync_runs_status"))
        batch.drop_index(batch.f("ix_sync_runs_kind"))
    op.drop_table("sync_runs")

    with op.batch_alter_table("seller_accounts", schema=None) as batch:
        batch.drop_column("cooldown_until")
        batch.drop_column("last_error")
        batch.drop_column("dialogs_at")
        batch.drop_column("dialogs")
        batch.drop_column("photo_at")
        batch.drop_column("has_photo")
        batch.drop_column("role")
