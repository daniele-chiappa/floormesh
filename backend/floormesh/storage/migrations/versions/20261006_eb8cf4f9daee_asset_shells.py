"""Asset Administration Shells beside entities (ADR-0049).

Revision ID: eb8cf4f9daee
Revises: cc3241014a25
Create Date: 2026-10-06 23:23:52.966177
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "eb8cf4f9daee"
down_revision: str | Sequence[str] | None = "cc3241014a25"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "asset_shells",
        sa.Column("workspace_id", sa.String(length=64), nullable=False),
        sa.Column("id", sa.String(length=2048), nullable=False),
        sa.Column("global_asset_id", sa.String(length=2048), nullable=True),
        sa.Column("id_short", sa.String(length=128), nullable=True),
        sa.Column("source", sa.String(length=200), nullable=False),
        sa.Column("environment", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "files",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("created_by", sa.UUID(), nullable=True),
        sa.Column(
            "created_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_asset_shells_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_asset_shells_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("workspace_id", "id", name=op.f("pk_asset_shells")),
    )
    op.create_index(
        op.f("ix_asset_shells_global_asset_id"), "asset_shells", ["global_asset_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_asset_shells_global_asset_id"), table_name="asset_shells")
    op.drop_table("asset_shells")
