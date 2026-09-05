"""a team is a label on the person

The Teams page said it in its own first sentence: *"a permission belongs to a person, never
to a team, so putting someone in a team changes what they are called, not what they may
do."* Two tables, a page, a drawer and seven routes to change what a person is called. The
operator made one team and could not say what it was for (**D60**).

`users.team` is the label. Every membership on record becomes that label — the first team a
person is in, by team id — and the two tables go. Reversible: the downgrade recreates them,
empty, and drops the column.

Revision ID: c3f9a7e25d18
Revises: b2e8f6d13c57
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "c3f9a7e25d18"
down_revision: str | None = "b2e8f6d13c57"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("team", sa.String(length=60), nullable=True))
    op.execute(
        """
        UPDATE users SET team = (
            SELECT t.name FROM team_members m JOIN teams t ON t.id = m.team_id
            WHERE m.user_id = users.id AND t.deleted_at IS NULL
            ORDER BY t.id LIMIT 1
        )
        """
    )
    op.drop_index("ix_team_members_user_id", table_name="team_members")
    op.drop_index("ix_team_members_team_id", table_name="team_members")
    op.drop_table("team_members")
    op.drop_index("ix_teams_deleted_at", table_name="teams")
    op.drop_table("teams")


def downgrade() -> None:
    op.create_table(
        "teams",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=60), nullable=False),
        sa.Column("name_key", sa.String(length=80), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.String(length=32), nullable=False),
        sa.Column("updated_at", sa.String(length=32), nullable=False),
        sa.Column("deleted_at", sa.String(length=32), nullable=True),
        sa.UniqueConstraint("name_key", name="uq_teams_name_key"),
    )
    op.create_index("ix_teams_deleted_at", "teams", ["deleted_at"])
    op.create_table(
        "team_members",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "team_id", sa.Integer(), sa.ForeignKey("teams.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("added_by", sa.Integer(), nullable=True),
        sa.Column("added_at", sa.String(length=32), nullable=False),
        sa.UniqueConstraint("team_id", "user_id", name="uq_team_members_team_user"),
    )
    op.create_index("ix_team_members_team_id", "team_members", ["team_id"])
    op.create_index("ix_team_members_user_id", "team_members", ["user_id"])
    with op.batch_alter_table("users") as batch:
        batch.drop_column("team")
