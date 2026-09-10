"""a program can hold a credential of its own — the api_keys table

**D75.** Everything in this app authenticates as a browser: a session cookie plus an
``X-Requested-With`` header, both checked on every mutating request. That is the right design
for the operator's own screen and it cannot be used by anything else, because a cookie is
*ambient* — the browser attaches it whether or not the code meant to send it — and the header
exists precisely to make that safe.

Another program on this machine has no browser and no cookie jar. It needs a credential it
sends on purpose, so this adds one: a key with a public prefix, a hashed secret, an explicit
list of scopes drawn from the same permission matrix people use, and a revocation date rather
than a delete.

Nothing about the existing surface changes. The loopback guard still refuses every request
addressed to any host but this machine, a key still cannot read a secret while the vault is
locked, and a key with no scopes can call only what needs no permission at all — which is the
read surface a pricing feed wants and the default this creates.

Reversible: :func:`downgrade` drops the table, and every key with it. Nothing else references
it — the audit log names a key by the string ``key:<name>``, not by id, so history survives
the table being dropped, which is the property that makes this safe to reverse.

Revision ID: c4e8a1f60b93
Revises: b7c2e91d4a68
Create Date: 2026-09-10 09:10:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "c4e8a1f60b93"
down_revision: str | None = "b7c2e91d4a68"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "api_keys",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(60), nullable=False),
        sa.Column("prefix", sa.String(16), nullable=False),
        sa.Column("secret_hash", sa.String(64), nullable=False),
        sa.Column("scopes", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.String(32), nullable=False),
        sa.Column("expires_at", sa.String(32), nullable=True),
        sa.Column("revoked_at", sa.String(32), nullable=True),
        sa.Column("last_used_at", sa.String(32), nullable=True),
        sa.Column("last_used_ip", sa.String(64), nullable=False, server_default=""),
        sa.Column("calls", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_api_keys_prefix", "api_keys", ["prefix"], unique=True)
    op.create_index("ix_api_keys_revoked_at", "api_keys", ["revoked_at"])


def downgrade() -> None:
    op.drop_index("ix_api_keys_revoked_at", table_name="api_keys")
    op.drop_index("ix_api_keys_prefix", table_name="api_keys")
    op.drop_table("api_keys")
