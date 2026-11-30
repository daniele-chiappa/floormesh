"""Conversations with the agent, and their delegated tokens, on a live view (ADR-0072):
each is on a map or on a view, one of the two.

Revision ID: 08150c0cfee0
Revises: 39df8e8793e4
Create Date: 2026-11-18 21:10:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "08150c0cfee0"
down_revision: str | Sequence[str] | None = "39df8e8793e4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ONE_SUBJECT = "(map_id IS NULL) <> (view_id IS NULL)"


def upgrade() -> None:
    for table in ("agent_conversations", "agent_tokens"):
        op.add_column(table, sa.Column("view_id", sa.Uuid(), nullable=True))
        op.alter_column(table, "map_id", existing_type=sa.Uuid(), nullable=True)
        op.create_foreign_key(
            op.f(f"fk_{table}_view_id_views"), table, "views", ["view_id"], ["id"],
            ondelete="CASCADE",
        )  # fmt: skip
        op.create_check_constraint(op.f(f"ck_{table}_one_subject"), table, ONE_SUBJECT)
    op.create_index(
        op.f("ix_agent_conversations_view_id"), "agent_conversations", ["view_id"], unique=False
    )
    op.create_index(
        "ix_agent_conversations_user_view",
        "agent_conversations",
        ["user_id", "view_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_agent_conversations_user_view", table_name="agent_conversations")
    op.drop_index(op.f("ix_agent_conversations_view_id"), table_name="agent_conversations")
    for table in ("agent_conversations", "agent_tokens"):
        # What was on a view has nothing to be on without it.
        op.execute(
            sa.table(table, sa.column("view_id")).delete().where(sa.column("view_id").isnot(None))
        )
        op.drop_constraint(op.f(f"ck_{table}_one_subject"), table, type_="check")
        op.drop_constraint(op.f(f"fk_{table}_view_id_views"), table, type_="foreignkey")
        op.alter_column(table, "map_id", existing_type=sa.Uuid(), nullable=False)
        op.drop_column(table, "view_id")
