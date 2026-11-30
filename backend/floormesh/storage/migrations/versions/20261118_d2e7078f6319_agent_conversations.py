"""Conversations with the agent in a map's editor (ADR-0071), and their turns as the
chat shows them again.

Revision ID: d2e7078f6319
Revises: 972ebf1496a5
Create Date: 2026-11-18 05:45:15.221122
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d2e7078f6319"
down_revision: str | Sequence[str] | None = "972ebf1496a5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agent_conversations",
        sa.Column("id", sa.UUID(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("map_id", sa.UUID(), nullable=False),
        sa.Column("session_id", sa.String(length=128), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="idle", nullable=False),
        sa.Column("cost_usd", sa.DOUBLE_PRECISION(), server_default=sa.text("0"), nullable=False),
        sa.Column("turns", sa.Integer(), server_default=sa.text("0"), nullable=False),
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
        sa.CheckConstraint(
            "status IN ('idle', 'working', 'ended')",
            name=op.f("ck_agent_conversations_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["map_id"],
            ["maps.id"],
            name=op.f("fk_agent_conversations_map_id_maps"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_agent_conversations_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent_conversations")),
    )
    op.create_index(
        op.f("ix_agent_conversations_map_id"), "agent_conversations", ["map_id"], unique=False
    )
    op.create_index(
        op.f("ix_agent_conversations_updated_at"),
        "agent_conversations",
        ["updated_at"],
        unique=False,
    )
    op.create_index(
        "ix_agent_conversations_user_map",
        "agent_conversations",
        ["user_id", "map_id"],
        unique=False,
    )
    op.create_table(
        "agent_turns",
        sa.Column("id", sa.UUID(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("conversation_id", sa.UUID(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("said", sa.Text(), nullable=False),
        sa.Column("reply", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "tools",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=16), nullable=True),
        sa.Column("cost_usd", sa.DOUBLE_PRECISION(), nullable=True),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column(
            "started_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("ended_at", postgresql.TIMESTAMP(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IS NULL OR status IN ('done', 'stopped', 'max_turns', 'max_budget', 'error')",
            name=op.f("ck_agent_turns_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["agent_conversations.id"],
            name=op.f("fk_agent_turns_conversation_id_agent_conversations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent_turns")),
        sa.UniqueConstraint(
            "conversation_id", "number", name=op.f("uq_agent_turns_conversation_id_number")
        ),
    )


def downgrade() -> None:
    op.drop_table("agent_turns")
    op.drop_index("ix_agent_conversations_user_map", table_name="agent_conversations")
    op.drop_index(op.f("ix_agent_conversations_updated_at"), table_name="agent_conversations")
    op.drop_index(op.f("ix_agent_conversations_map_id"), table_name="agent_conversations")
    op.drop_table("agent_conversations")
