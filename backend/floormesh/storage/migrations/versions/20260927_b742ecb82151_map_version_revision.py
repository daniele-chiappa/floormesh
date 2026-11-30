"""Count the edits of a map version, for `If-Match` on drafts (ADR-0016).

Revision ID: b742ecb82151
Revises: e451ec8b0431
Create Date: 2026-09-27 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b742ecb82151"
down_revision: str | Sequence[str] | None = "e451ec8b0431"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "map_versions",
        sa.Column("revision", sa.Integer(), server_default=sa.text("1"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("map_versions", "revision")
