"""Widgets defined in the web client, with versions and files (ADR-0018).

Revision ID: c3f1a9d27e54
Revises: a62091e1f822
Create Date: 2026-09-27 20:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c3f1a9d27e54"
down_revision: str | Sequence[str] | None = "a62091e1f822"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "widgets",
        sa.Column("id", sa.UUID(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("workspace_id", sa.String(length=64), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("published_version_id", sa.UUID(), nullable=True),
        sa.Column("created_by", sa.UUID(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_widgets_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_widgets_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_widgets")),
        sa.UniqueConstraint("workspace_id", "slug", name=op.f("uq_widgets_workspace_id_slug")),
    )
    op.create_table(
        "widget_versions",
        sa.Column("id", sa.UUID(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("widget_id", sa.UUID(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("spec", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("revision", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("created_by", sa.UUID(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('draft', 'published', 'archived')",
            name=op.f("ck_widget_versions_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_widget_versions_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["widget_id"],
            ["widgets.id"],
            name=op.f("fk_widget_versions_widget_id_widgets"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_widget_versions")),
        sa.UniqueConstraint(
            "widget_id", "number", name=op.f("uq_widget_versions_widget_id_number")
        ),
    )
    op.create_index(
        "uq_widget_versions_one_draft",
        "widget_versions",
        ["widget_id"],
        unique=True,
        postgresql_where=sa.text("status = 'draft'"),
    )
    # widgets and widget_versions reference each other: add the cycle's second edge last.
    op.create_foreign_key(
        op.f("fk_widgets_published_version_id_widget_versions"),
        "widgets",
        "widget_versions",
        ["published_version_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_table(
        "widget_files",
        sa.Column("version_id", sa.UUID(), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("asset_key", sa.String(length=1024), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("content_type", sa.String(length=128), nullable=False),
        sa.ForeignKeyConstraint(
            ["version_id"],
            ["widget_versions.id"],
            name=op.f("fk_widget_files_version_id_widget_versions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("version_id", "name", name=op.f("pk_widget_files")),
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_widgets_published_version_id_widget_versions"), "widgets", type_="foreignkey"
    )
    op.drop_table("widget_files")
    op.drop_index(
        "uq_widget_versions_one_draft",
        table_name="widget_versions",
        postgresql_where=sa.text("status = 'draft'"),
    )
    op.drop_table("widget_versions")
    op.drop_table("widgets")
