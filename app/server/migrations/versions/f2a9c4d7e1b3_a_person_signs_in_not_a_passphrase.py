"""a person signs in, not a passphrase

Until now the only credential was the vault passphrase and the only actor was "operator".
That was right for one human on one machine, and PRODUCT.md §4 said so while asking for the
seam — a `require_role` dependency and a role column — to be built ahead of the people.

The people have arrived. Four tables: `users` (a sign-in, a role, named grants, and the
counters a login screen wants to show), `teams` and `team_members` (grouping, nothing more),
and `login_events` (every attempt, whatever came of it, with the address and the device it
came from). The passphrase keeps its one real job — unwrapping the data key — and stops being
an identity.

Additive only. No existing row is touched, and an installation that never creates a user
behaves exactly as before: `services/auth` keeps the passphrase-only session alive until an
owner claims the installation (**D55**). The installation-wide `settings.twofa` row is moved to
that owner *at claim time*, by the service, not here — it is sealed with the vault key and a
migration runs before anybody has typed the passphrase.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "f2a9c4d7e1b3"
down_revision = "e7b2d4a91c63"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("username", sa.String(length=32), nullable=False),
        sa.Column("username_key", sa.String(length=48), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("email_key", sa.String(length=270), nullable=False),
        sa.Column("phone", sa.String(length=20), nullable=False, server_default=""),
        sa.Column("full_name", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column(
            "role",
            sa.Enum("owner", "admin", "member", name="user_role", native_enum=False, length=32),
            nullable=False,
            server_default="member",
        ),
        sa.Column("extra_permissions", sa.JSON(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("must_change_password", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("twofa_enc", sa.LargeBinary(), nullable=True),
        sa.Column("avatar_at", sa.String(length=32), nullable=True),
        sa.Column("login_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed_login_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("first_login_at", sa.String(length=32), nullable=True),
        sa.Column("last_login_at", sa.String(length=32), nullable=True),
        sa.Column("last_login_ip", sa.String(length=64), nullable=True),
        sa.Column("last_failed_at", sa.String(length=32), nullable=True),
        sa.Column("locked_until", sa.String(length=32), nullable=True),
        sa.Column("password_changed_at", sa.String(length=32), nullable=True),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.String(length=32), nullable=False),
        sa.Column("updated_at", sa.String(length=32), nullable=False),
        sa.Column("deleted_at", sa.String(length=32), nullable=True),
        sa.UniqueConstraint("username_key", name="uq_users_username_key"),
        sa.UniqueConstraint("email_key", name="uq_users_email_key"),
    )
    op.create_index("ix_users_role", "users", ["role"])
    op.create_index("ix_users_active", "users", ["active"])
    op.create_index("ix_users_deleted_at", "users", ["deleted_at"])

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

    op.create_table(
        "login_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("identifier", sa.String(length=254), nullable=False, server_default=""),
        sa.Column("username", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("email", sa.String(length=254), nullable=False, server_default=""),
        sa.Column("at", sa.String(length=32), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "success", "failed", "locked", name="login_status", native_enum=False, length=32
            ),
            nullable=False,
        ),
        sa.Column("reason", sa.String(length=40), nullable=True),
        sa.Column("ip", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("user_agent", sa.String(length=512), nullable=False, server_default=""),
        sa.Column("browser", sa.String(length=40), nullable=False, server_default=""),
        sa.Column("os", sa.String(length=40), nullable=False, server_default=""),
        sa.Column("device", sa.String(length=16), nullable=False, server_default=""),
        sa.Column("session_id", sa.String(length=24), nullable=True),
        sa.Column("logout_at", sa.String(length=32), nullable=True),
        sa.Column("logout_reason", sa.String(length=24), nullable=True),
    )
    op.create_index("ix_login_events_user_id", "login_events", ["user_id"])
    op.create_index("ix_login_events_at", "login_events", ["at"])
    op.create_index("ix_login_events_status", "login_events", ["status"])
    op.create_index("ix_login_events_session_id", "login_events", ["session_id"])
    op.create_index("ix_login_events_user_at", "login_events", ["user_id", "at"])
    op.create_index("ix_login_events_status_at", "login_events", ["status", "at"])


def downgrade() -> None:
    op.drop_table("login_events")
    op.drop_table("team_members")
    op.drop_table("teams")
    op.drop_table("users")
