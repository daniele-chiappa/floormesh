"""What the agent proposed in a turn, in a live view (ADR-0073).

Revision ID: 5c2f7a9e1b44
Revises: b76125e6c03a
Create Date: 2026-11-20 14:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "5c2f7a9e1b44"
down_revision: str | Sequence[str] | None = "b76125e6c03a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "agent_turns",
        sa.Column("proposals", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("agent_turns", "proposals")
