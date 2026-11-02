"""The indexes the worker reads.

`claim_one` reads every live account lease on every claim — up to six times a second — and
`accounts.lease_until` had no index, so that was a full scan of the table each time. The
sweeps ask `tasks` one account at a time ("is there open work for this number?") and
`tasks.account_id` had none either. The Lanes panel counts the DONE rows of the last hour
every 2.5 s with no index on `updated_at`, and `sell_runs.state` — read by `sellers_running`
on every admission — had none. Fine at 1,600 accounts; the whole fill thread's budget at
50,000.

`if_not_exists`, as `b3d9e2f47a61` did, because a database made by `create_all` from the
newer models already has them.

Revision ID: 5d1c2e9f7a3b
Revises: 19c7a4e2b6d8
Create Date: 2026-11-01
"""

from __future__ import annotations

from alembic import op

revision: str = "5d1c2e9f7a3b"
down_revision: str | None = "19c7a4e2b6d8"
branch_labels = None
depends_on = None

INDEXES: tuple[tuple[str, str, list[str]], ...] = (
    ("ix_accounts_lease_until", "accounts", ["lease_until"]),
    ("ix_tasks_account_state", "tasks", ["account_id", "state"]),
    ("ix_tasks_state_updated", "tasks", ["state", "updated_at"]),
    ("ix_sell_runs_state", "sell_runs", ["state"]),
)


def upgrade() -> None:
    for name, table, columns in INDEXES:
        op.create_index(name, table, columns, unique=False, if_not_exists=True)


def downgrade() -> None:
    for name, table, _columns in reversed(INDEXES):
        op.drop_index(name, table_name=table, if_exists=True)
