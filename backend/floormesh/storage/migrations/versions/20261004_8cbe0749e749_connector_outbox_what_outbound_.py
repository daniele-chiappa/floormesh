"""connector outbox: what outbound connectors deliver at least once (ADR-0042)

Revision ID: 8cbe0749e749
Revises: 65bd4d17b4f1
Create Date: 2026-10-04 10:03:11.951488
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "8cbe0749e749"
down_revision: str | Sequence[str] | None = "65bd4d17b4f1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Removed with its instance; pending rows are found by connector and due time.
    op.create_table(
        "connector_outbox",
        sa.Column("id", sa.UUID(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("workspace_id", sa.String(length=64), nullable=False),
        sa.Column("connector_id", sa.String(length=128), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("message", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "next_attempt_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("delivered_at", postgresql.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("failed_at", postgresql.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["workspace_id", "connector_id"],
            ["connector_instances.workspace_id", "connector_instances.id"],
            name=op.f("fk_connector_outbox_workspace_id_connector_instances"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_connector_outbox")),
    )
    op.create_index(
        op.f("ix_connector_outbox_connector_id_created_at"),
        "connector_outbox",
        ["connector_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_connector_outbox_due",
        "connector_outbox",
        ["connector_id", "next_attempt_at"],
        unique=False,
        postgresql_where=sa.text("delivered_at IS NULL AND failed_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "ix_connector_outbox_due",
        table_name="connector_outbox",
        postgresql_where=sa.text("delivered_at IS NULL AND failed_at IS NULL"),
    )
    op.drop_index(
        op.f("ix_connector_outbox_connector_id_created_at"), table_name="connector_outbox"
    )
    op.drop_table("connector_outbox")
