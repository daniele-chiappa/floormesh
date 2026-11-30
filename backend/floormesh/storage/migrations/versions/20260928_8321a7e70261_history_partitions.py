"""History of states and events, all history in daily partitions (ADR-0023).

`position_history` becomes partitioned by day, its rows kept; `entity_history`
and `event_history` are new. Partitions are made at run time
(`floormesh.storage.partitions`); this migration only makes those of the days
the existing positions fall on.

Revision ID: 8321a7e70261
Revises: d8e2b4c61f03
Create Date: 2026-09-28 12:00:00.000000
"""

from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "8321a7e70261"
down_revision: str | Sequence[str] | None = "d8e2b4c61f03"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TIMESTAMP = postgresql.TIMESTAMP(timezone=True)
DOUBLE: sa.DOUBLE_PRECISION[float] = sa.DOUBLE_PRECISION()


def _positions(partitioned: bool) -> None:
    op.create_table(
        "position_history",
        sa.Column("entity_id", sa.String(length=128), nullable=False),
        sa.Column("ts", TIMESTAMP, nullable=False),
        sa.Column("kind", sa.String(length=64), nullable=False),
        sa.Column("floor", sa.String(length=128), nullable=False),
        sa.Column("x", DOUBLE, nullable=False),
        sa.Column("y", DOUBLE, nullable=False),
        sa.Column("z", DOUBLE, nullable=False),
        sa.Column("theta", DOUBLE, nullable=True),
        sa.Column("received_at", TIMESTAMP, nullable=False),
        sa.PrimaryKeyConstraint("entity_id", "ts", name=op.f("pk_position_history")),
        postgresql_partition_by="RANGE (ts)" if partitioned else None,
    )
    op.create_index(
        "ix_position_history_ts_brin",
        "position_history",
        ["ts"],
        unique=False,
        postgresql_using="brin",
    )


def _set_aside_positions(suffix: str) -> str:
    """Rename `position_history` (and its constraint and index) out of the way."""
    old = f"position_history_{suffix}"
    op.execute(f"ALTER TABLE position_history RENAME TO {old}")
    op.execute(f"ALTER TABLE {old} RENAME CONSTRAINT pk_position_history TO pk_{old}")
    op.execute(f"ALTER INDEX ix_position_history_ts_brin RENAME TO ix_{old}_ts_brin")
    return old


def _partition(table: str, day: date) -> None:
    start = datetime.combine(day, time(), tzinfo=UTC)
    end = start + timedelta(days=1)
    op.execute(
        f'CREATE TABLE IF NOT EXISTS "{table}_p{day:%Y%m%d}" PARTITION OF "{table}"'
        f" FOR VALUES FROM ('{start.isoformat()}') TO ('{end.isoformat()}')"
    )


def _copy_positions(old: str) -> None:
    columns = "entity_id, ts, kind, floor, x, y, z, theta, received_at"
    # `old` is one of this module's names, never input.
    op.execute(f"INSERT INTO position_history ({columns}) SELECT {columns} FROM {old}")  # noqa: S608


def upgrade() -> None:
    old = _set_aside_positions("unpartitioned")
    _positions(partitioned=True)
    days = op.get_bind().execute(
        sa.text(f"SELECT DISTINCT (ts AT TIME ZONE 'UTC')::date FROM {old}")  # noqa: S608
    )
    for (day,) in days.all():
        _partition("position_history", day)
    _copy_positions(old)
    op.drop_table(old)

    op.create_table(
        "entity_history",
        sa.Column("entity_id", sa.String(length=128), nullable=False),
        sa.Column("ts", TIMESTAMP, nullable=False),
        sa.Column("kind", sa.String(length=64), nullable=False),
        sa.Column("op", sa.String(length=8), nullable=False),
        sa.Column(
            "data",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "op IN ('full', 'change', 'removed')", name=op.f("ck_entity_history_op_valid")
        ),
        sa.PrimaryKeyConstraint("entity_id", "ts", name=op.f("pk_entity_history")),
        postgresql_partition_by="RANGE (ts)",
    )
    op.create_index("ix_entity_history_ts_brin", "entity_history", ["ts"], postgresql_using="brin")
    op.create_table(
        "event_history",
        sa.Column("ts", TIMESTAMP, nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("type", sa.String(length=64), nullable=False),
        sa.Column("entity_id", sa.String(length=128), nullable=True),
        sa.Column("kind", sa.String(length=64), nullable=True),
        sa.Column("subject", sa.String(length=128), nullable=True),
        sa.Column("data", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.PrimaryKeyConstraint("ts", "id", name=op.f("pk_event_history")),
        postgresql_partition_by="RANGE (ts)",
    )
    op.create_index("ix_event_history_ts_brin", "event_history", ["ts"], postgresql_using="brin")
    op.create_index("ix_event_history_entity_id_ts", "event_history", ["entity_id", "ts"])


def downgrade() -> None:
    op.drop_table("event_history")
    op.drop_table("entity_history")
    old = _set_aside_positions("partitioned")
    _positions(partitioned=False)
    _copy_positions(old)
    op.drop_table(old)
