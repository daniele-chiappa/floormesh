"""Hourly totals (ADR-0048): counters' growth by the hour, in monthly partitions.

Partitions are made at run time (`floormesh.storage.partitions`).

Revision ID: cc3241014a25
Revises: 8cbe0749e749
Create Date: 2026-10-06 20:52:03.809323
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "cc3241014a25"
down_revision: str | Sequence[str] | None = "8cbe0749e749"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "hourly_totals",
        sa.Column("entity_id", sa.String(length=128), nullable=False),
        sa.Column("total", sa.String(length=32), nullable=False),
        sa.Column("ts", postgresql.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("kind", sa.String(length=64), nullable=False),
        sa.Column("growth", sa.DOUBLE_PRECISION(), nullable=False),
        sa.Column("readings", sa.Integer(), nullable=False),
        sa.Column("covered", sa.DOUBLE_PRECISION(), nullable=False),
        sa.Column("last_at", postgresql.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("last_value", sa.DOUBLE_PRECISION(), nullable=True),
        sa.PrimaryKeyConstraint("entity_id", "total", "ts", name=op.f("pk_hourly_totals")),
        postgresql_partition_by="RANGE (ts)",
    )
    op.create_index(
        "ix_hourly_totals_ts_brin", "hourly_totals", ["ts"], unique=False, postgresql_using="brin"
    )


def downgrade() -> None:
    op.drop_index("ix_hourly_totals_ts_brin", table_name="hourly_totals", postgresql_using="brin")
    op.drop_table("hourly_totals")
