"""The stops of entities that produce, one by one (ADR-0055).

Revision ID: 2867cfda44cb
Revises: 7dbd5f779cf6
Create Date: 2026-10-11 08:54:23.521058
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "2867cfda44cb"
down_revision: str | Sequence[str] | None = "7dbd5f779cf6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "oee_stops",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("entity_id", sa.String(length=128), nullable=False),
        sa.Column("started_at", postgresql.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("ended_at", postgresql.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("reason", sa.String(length=22), nullable=True),
        sa.Column("given_by", sa.String(length=200), nullable=True),
        sa.Column("given_at", postgresql.TIMESTAMP(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_oee_stops")),
    )
    op.create_index(
        op.f("ix_oee_stops_entity_id_started_at"),
        "oee_stops",
        ["entity_id", "started_at"],
        unique=False,
    )
    op.create_index(op.f("ix_oee_stops_started_at"), "oee_stops", ["started_at"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_oee_stops_started_at"), table_name="oee_stops")
    op.drop_index(op.f("ix_oee_stops_entity_id_started_at"), table_name="oee_stops")
    op.drop_table("oee_stops")
