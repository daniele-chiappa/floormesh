"""Gitea-style access (ADR-0007) and sessions: usernames, instance admins, teams,
collaborators, map visibility, browser sessions.

Revision ID: e7c45a74a1e2
Revises: 4a5d0521c266
Create Date: 2026-09-26 16:05:12.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e7c45a74a1e2"
down_revision: str | Sequence[str] | None = "4a5d0521c266"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NOW = sa.text("now()")
UUIDV7 = sa.text("uuidv7()")
ACCESS_LEVELS = "access IN ('read', 'write', 'admin')"
RESOURCE_TYPES = "resource_type IN ('map', 'view')"


def upgrade() -> None:
    # --- users: username (backfilled from the e-mail), optional e-mail, admins ---
    op.add_column("users", sa.Column("username", sa.String(length=64), nullable=True))
    op.execute(
        "UPDATE users SET username = lower(split_part(email, '@', 1)) || '-' || left(id::text, 8)"
    )
    op.alter_column("users", "username", nullable=False)
    op.create_unique_constraint(op.f("uq_users_username"), "users", ["username"])
    op.create_check_constraint(
        op.f("ck_users_username_lower_case"), "users", "username = lower(username)"
    )
    op.alter_column("users", "email", existing_type=sa.String(length=320), nullable=True)
    op.add_column(
        "users",
        sa.Column("is_admin", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )

    # --- memberships: access now comes from teams, collaborators and visibility ---
    op.drop_column("memberships", "permissions")
    op.drop_column("memberships", "role")

    # --- per-resource access: collaborators replace resource_grants ---
    op.drop_index(op.f("ix_resource_grants_user_id"), table_name="resource_grants")
    op.drop_table("resource_grants")
    op.create_table(
        "collaborators",
        sa.Column("id", sa.UUID(), server_default=UUIDV7, nullable=False),
        sa.Column("workspace_id", sa.String(length=64), nullable=False),
        sa.Column("resource_type", sa.String(length=16), nullable=False),
        sa.Column("resource_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("access", sa.String(length=16), nullable=False),
        sa.Column(
            "created_at", postgresql.TIMESTAMP(timezone=True), server_default=NOW, nullable=False
        ),
        sa.CheckConstraint(ACCESS_LEVELS, name=op.f("ck_collaborators_access_valid")),
        sa.CheckConstraint(RESOURCE_TYPES, name=op.f("ck_collaborators_resource_type_valid")),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_collaborators_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_collaborators_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_collaborators")),
        sa.UniqueConstraint(
            "resource_type",
            "resource_id",
            "user_id",
            name=op.f("uq_collaborators_resource_type_resource_id_user_id"),
        ),
    )
    op.create_index(op.f("ix_collaborators_user_id"), "collaborators", ["user_id"])

    # --- teams ---
    op.create_table(
        "teams",
        sa.Column("id", sa.UUID(), server_default=UUIDV7, nullable=False),
        sa.Column("workspace_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("access", sa.String(length=16), nullable=False),
        sa.Column("includes_all", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("can_create", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "permissions",
            postgresql.ARRAY(sa.String(length=64)),
            server_default=sa.text("'{}'::varchar[]"),
            nullable=False,
        ),
        sa.Column(
            "created_at", postgresql.TIMESTAMP(timezone=True), server_default=NOW, nullable=False
        ),
        sa.CheckConstraint(ACCESS_LEVELS, name=op.f("ck_teams_access_valid")),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_teams_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teams")),
        sa.UniqueConstraint("workspace_id", "name", name=op.f("uq_teams_workspace_id_name")),
    )
    op.create_table(
        "team_members",
        sa.Column("team_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["team_id"],
            ["teams.id"],
            name=op.f("fk_team_members_team_id_teams"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_team_members_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("team_id", "user_id", name=op.f("pk_team_members")),
    )
    op.create_index(op.f("ix_team_members_user_id"), "team_members", ["user_id"])
    op.create_table(
        "team_resources",
        sa.Column("team_id", sa.UUID(), nullable=False),
        sa.Column("resource_type", sa.String(length=16), nullable=False),
        sa.Column("resource_id", sa.UUID(), nullable=False),
        sa.CheckConstraint(RESOURCE_TYPES, name=op.f("ck_team_resources_resource_type_valid")),
        sa.ForeignKeyConstraint(
            ["team_id"],
            ["teams.id"],
            name=op.f("fk_team_resources_team_id_teams"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "team_id", "resource_type", "resource_id", name=op.f("pk_team_resources")
        ),
    )

    # --- visibility of maps; views record their creator like maps do ---
    op.add_column(
        "maps",
        sa.Column(
            "visibility", sa.String(length=16), server_default=sa.text("'private'"), nullable=False
        ),
    )
    op.create_check_constraint(
        op.f("ck_maps_visibility_valid"), "maps", "visibility IN ('private', 'workspace', 'public')"
    )
    op.add_column("views", sa.Column("created_by", sa.UUID(), nullable=True))
    op.execute("UPDATE views SET created_by = owner_id")
    op.drop_constraint(op.f("fk_views_owner_id_users"), "views", type_="foreignkey")
    op.drop_column("views", "owner_id")
    op.create_foreign_key(
        op.f("fk_views_created_by_users"),
        "views",
        "users",
        ["created_by"],
        ["id"],
        ondelete="SET NULL",
    )

    # --- browser sessions ---
    op.create_table(
        "sessions",
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at", postgresql.TIMESTAMP(timezone=True), server_default=NOW, nullable=False
        ),
        sa.Column("expires_at", postgresql.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("last_seen_at", postgresql.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("user_agent", sa.String(length=256), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_sessions_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("token_hash", name=op.f("pk_sessions")),
    )
    op.create_index(op.f("ix_sessions_user_id"), "sessions", ["user_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_sessions_user_id"), table_name="sessions")
    op.drop_table("sessions")

    op.add_column("views", sa.Column("owner_id", sa.UUID(), nullable=True))
    op.execute("UPDATE views SET owner_id = created_by")
    op.drop_constraint(op.f("fk_views_created_by_users"), "views", type_="foreignkey")
    op.drop_column("views", "created_by")
    op.create_foreign_key(
        op.f("fk_views_owner_id_users"), "views", "users", ["owner_id"], ["id"], ondelete="SET NULL"
    )
    op.drop_constraint(op.f("ck_maps_visibility_valid"), "maps", type_="check")
    op.drop_column("maps", "visibility")

    op.drop_table("team_resources")
    op.drop_index(op.f("ix_team_members_user_id"), table_name="team_members")
    op.drop_table("team_members")
    op.drop_table("teams")
    op.drop_index(op.f("ix_collaborators_user_id"), table_name="collaborators")
    op.drop_table("collaborators")
    op.create_table(
        "resource_grants",
        sa.Column("id", sa.UUID(), server_default=UUIDV7, nullable=False),
        sa.Column("workspace_id", sa.String(length=64), nullable=False),
        sa.Column("resource_type", sa.String(length=16), nullable=False),
        sa.Column("resource_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column(
            "created_at", postgresql.TIMESTAMP(timezone=True), server_default=NOW, nullable=False
        ),
        sa.CheckConstraint(RESOURCE_TYPES, name=op.f("ck_resource_grants_resource_type_valid")),
        sa.CheckConstraint(
            "role IN ('owner', 'editor', 'viewer')", name=op.f("ck_resource_grants_role_valid")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_resource_grants_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_resource_grants_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_resource_grants")),
        sa.UniqueConstraint(
            "resource_type",
            "resource_id",
            "user_id",
            name=op.f("uq_resource_grants_resource_type_resource_id_user_id"),
        ),
    )
    op.create_index(op.f("ix_resource_grants_user_id"), "resource_grants", ["user_id"])

    op.add_column(
        "memberships",
        sa.Column("role", sa.String(length=16), server_default=sa.text("'viewer'"), nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_memberships_role_valid"), "memberships", "role IN ('admin', 'editor', 'viewer')"
    )
    op.add_column(
        "memberships",
        sa.Column(
            "permissions",
            postgresql.ARRAY(sa.String(length=64)),
            server_default=sa.text("'{}'::varchar[]"),
            nullable=False,
        ),
    )
    op.alter_column("memberships", "role", server_default=None)

    op.drop_column("users", "is_admin")
    op.execute("UPDATE users SET email = username || '@invalid' WHERE email IS NULL")
    op.alter_column("users", "email", existing_type=sa.String(length=320), nullable=False)
    op.drop_constraint(op.f("ck_users_username_lower_case"), "users", type_="check")
    op.drop_constraint(op.f("uq_users_username"), "users", type_="unique")
    op.drop_column("users", "username")
