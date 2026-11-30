"""What an agent's turn last showed on the map, in a live view (ADR-0072).

Revision ID: b76125e6c03a
Revises: 08150c0cfee0
Create Date: 2026-11-19 07:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b76125e6c03a"
down_revision: str | Sequence[str] | None = "08150c0cfee0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "agent_turns", sa.Column("shown", postgresql.JSONB(astext_type=sa.Text()), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("agent_turns", "shown")
