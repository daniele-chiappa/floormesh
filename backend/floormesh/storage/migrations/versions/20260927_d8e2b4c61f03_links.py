"""Physical links between entities (ADR-0021).

Revision ID: d8e2b4c61f03
Revises: c3f1a9d27e54
Create Date: 2026-09-27 22:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d8e2b4c61f03"
down_revision: str | Sequence[str] | None = "c3f1a9d27e54"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "links",
        sa.Column("workspace_id", sa.String(length=64), nullable=False),
        sa.Column("id", sa.String(length=128), nullable=False),
        sa.Column("spec", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("a_entity", sa.String(length=128), nullable=False),
        sa.Column("b_entity", sa.String(length=128), nullable=False),
        sa.Column(
            "source", sa.String(length=128), server_default=sa.text("'manual'"), nullable=False
        ),
        sa.Column("revision", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_links_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_links_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["users.id"],
            name=op.f("fk_links_updated_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("workspace_id", "id", name=op.f("pk_links")),
    )
    op.create_index(
        op.f("ix_links_workspace_id_a_entity"), "links", ["workspace_id", "a_entity"], unique=False
    )
    op.create_index(
        op.f("ix_links_workspace_id_b_entity"), "links", ["workspace_id", "b_entity"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_links_workspace_id_b_entity"), table_name="links")
    op.drop_index(op.f("ix_links_workspace_id_a_entity"), table_name="links")
    op.drop_table("links")
