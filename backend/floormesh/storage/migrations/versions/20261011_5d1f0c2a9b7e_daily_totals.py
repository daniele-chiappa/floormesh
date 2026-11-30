"""Hourly totals added up by day in the site's time zone (ADR-0056).

The days are made by the server when it starts, from the hours kept: the site's time zone
is in its shifts file, which a migration does not read.

Revision ID: 5d1f0c2a9b7e
Revises: 2867cfda44cb
Create Date: 2026-10-11 17:10:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "5d1f0c2a9b7e"
down_revision: str | Sequence[str] | None = "2867cfda44cb"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "daily_totals",
        sa.Column("zone", sa.String(length=64), nullable=False),
        sa.Column("entity_id", sa.String(length=128), nullable=False),
        sa.Column("total", sa.String(length=32), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("kind", sa.String(length=64), nullable=False),
        sa.Column("growth", sa.DOUBLE_PRECISION(), nullable=False),
        sa.Column("readings", sa.Integer(), nullable=False),
        sa.Column("covered", sa.DOUBLE_PRECISION(), nullable=False),
        sa.PrimaryKeyConstraint(
            "zone", "entity_id", "total", "day", "kind", name=op.f("pk_daily_totals")
        ),
    )
    op.create_index(op.f("ix_daily_totals_zone_day"), "daily_totals", ["zone", "day"], unique=False)
    op.create_table(
        "daily_totals_zones",
        sa.Column("zone", sa.String(length=64), nullable=False),
        sa.Column("made_at", postgresql.TIMESTAMP(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("zone", name=op.f("pk_daily_totals_zones")),
    )


def downgrade() -> None:
    op.drop_table("daily_totals_zones")
    op.drop_index(op.f("ix_daily_totals_zone_day"), table_name="daily_totals")
    op.drop_table("daily_totals")
