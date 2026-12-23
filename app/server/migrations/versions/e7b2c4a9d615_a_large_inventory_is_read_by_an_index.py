"""A large inventory and a long queue are read by an index, not read through.

Four additions for an installation that holds tens of thousands of numbers (D264):

``ix_tasks_kind_state_next_run`` gives a claim the first due tasks of one kind of work in the
order it wants them. An import of 40,000 numbers leaves 40,000 proofs of sign-in waiting, and
every claim read and sorted all of them: 45 ms a claim, under 1 ms with this.

``ix_tasks_account_kind`` gives the health scan each account's newest proof of sign-in. With
no index that begins with the account the database walked every proof there is, once for each
account of the import, on every poll of the page: 68 s with 40,000 waiting, 17 ms with this.

``ix_accounts_imported_at`` and ``ix_accounts_availability_imported`` give the Inventory list
its page, newest first, for all accounts and for one availability. Without them the page read
every account and sorted them to show fifty: 195 ms at 40,000 accounts, under 1 ms with these.

Additions only: nothing is rebuilt and no row changes.

Revision ID: e7b2c4a9d615
Revises: d1a6f3c8b047
Create Date: 2026-12-23
"""

from __future__ import annotations

from alembic import op

revision: str = "e7b2c4a9d615"
down_revision: str | None = "d1a6f3c8b047"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_tasks_kind_state_next_run", "tasks", ["kind", "state", "next_run_at"], unique=False
    )
    op.create_index("ix_tasks_account_kind", "tasks", ["account_id", "kind"], unique=False)
    op.create_index("ix_accounts_imported_at", "accounts", ["imported_at"], unique=False)
    op.create_index(
        "ix_accounts_availability_imported",
        "accounts",
        ["availability", "imported_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_accounts_availability_imported", table_name="accounts")
    op.drop_index("ix_accounts_imported_at", table_name="accounts")
    op.drop_index("ix_tasks_account_kind", table_name="tasks")
    op.drop_index("ix_tasks_kind_state_next_run", table_name="tasks")
