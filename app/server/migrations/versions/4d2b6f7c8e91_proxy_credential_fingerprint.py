"""proxy credential fingerprint identity

Proxy deduplication used (kind, host, port, username). The live stock shares one
username across 22 accounts with 22 different passwords, so every account after the
first was associated with the wrong credential. The identity now includes a SHA-256
fingerprint of the credential pair; the password itself never enters the index.

Existing rows get a ``legacy`` fingerprint — they predate the rule and the refresh
workflow re-associates accounts to correctly-fingerprinted rows.

Revision ID: 4d2b6f7c8e91
Revises: 3c7e9f1a5b82
Create Date: 2026-08-27 09:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "4d2b6f7c8e91"
down_revision: str | None = "3c7e9f1a5b82"
branch_labels = None
depends_on = None


def _save_account_proxy_refs() -> None:
    """SQLite batch mode recreates ``proxies``, and the accounts FK is
    ``ON DELETE SET NULL`` — re-pointing the table would silently clear every
    ``Account.proxy_id``. Park the references and restore them afterwards."""
    op.execute(
        "CREATE TEMP TABLE _proxy_refs AS SELECT id AS account_id, proxy_id FROM accounts "
        "WHERE proxy_id IS NOT NULL"
    )


def _restore_account_proxy_refs() -> None:
    op.execute(
        "UPDATE accounts SET proxy_id = ("
        "SELECT proxy_id FROM _proxy_refs WHERE account_id = accounts.id"
        ") WHERE id IN (SELECT account_id FROM _proxy_refs)"
    )
    op.execute("DROP TABLE _proxy_refs")


def upgrade() -> None:
    op.add_column(
        "proxies",
        sa.Column("credential_fingerprint", sa.String(length=64), nullable=True),
    )
    op.execute("UPDATE proxies SET credential_fingerprint = 'legacy' WHERE credential_fingerprint IS NULL")
    _save_account_proxy_refs()
    with op.batch_alter_table("proxies") as batch_op:
        batch_op.alter_column("credential_fingerprint", nullable=False)
        batch_op.drop_constraint("uq_proxy_identity", type_="unique")
        batch_op.create_unique_constraint(
            "uq_proxy_identity_v2",
            ["kind", "host", "port", "username", "credential_fingerprint"],
        )
    _restore_account_proxy_refs()


def downgrade() -> None:
    _save_account_proxy_refs()
    with op.batch_alter_table("proxies") as batch_op:
        batch_op.drop_constraint("uq_proxy_identity_v2", type_="unique")
        batch_op.create_unique_constraint(
            "uq_proxy_identity", ["kind", "host", "port", "username"]
        )
        batch_op.drop_column("credential_fingerprint")
    _restore_account_proxy_refs()
