"""location states: what the warehouse system says of each storage location (ADR-0040)

Revision ID: ebcb140be231
Revises: 0e62233dda8d
Create Date: 2026-10-03 19:58:19.099645
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "ebcb140be231"
down_revision: str | Sequence[str] | None = "0e62233dda8d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Sparse, by map and code: only the locations a warehouse system has spoken of.
    op.create_table(
        "location_states",
        sa.Column("map_id", sa.UUID(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("occupancy", sa.String(length=16), nullable=True),
        sa.Column(
            "items",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "attributes",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("updated_at", postgresql.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("source", sa.String(length=128), nullable=False),
        sa.Column(
            "written_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "occupancy IS NULL OR occupancy IN ('empty', 'partial', 'full', 'blocked')",
            name=op.f("ck_location_states_occupancy_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["map_id"], ["maps.id"], name=op.f("fk_location_states_map_id_maps"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("map_id", "code", name=op.f("pk_location_states")),
    )


def downgrade() -> None:
    op.drop_table("location_states")
