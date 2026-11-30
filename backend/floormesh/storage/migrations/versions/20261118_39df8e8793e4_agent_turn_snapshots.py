"""What Undo needs of an agent's turn (ADR-0071): the draft when it began, its ETag when
it ended, why it cannot be taken back, when it was.

Revision ID: 39df8e8793e4
Revises: d2e7078f6319
Create Date: 2026-11-18 06:21:53.666432
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "39df8e8793e4"
down_revision: str | Sequence[str] | None = "d2e7078f6319"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "agent_turns", sa.Column("before", postgresql.JSONB(astext_type=sa.Text()), nullable=True)
    )
    op.add_column("agent_turns", sa.Column("after_etag", sa.String(length=64), nullable=True))
    op.add_column("agent_turns", sa.Column("undo_refused", sa.Text(), nullable=True))
    op.add_column(
        "agent_turns", sa.Column("undone_at", postgresql.TIMESTAMP(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("agent_turns", "undone_at")
    op.drop_column("agent_turns", "undo_refused")
    op.drop_column("agent_turns", "after_etag")
    op.drop_column("agent_turns", "before")
