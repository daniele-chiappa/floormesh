"""Keep the warnings of a map version's last build.

Revision ID: e451ec8b0431
Revises: e7c45a74a1e2
Create Date: 2026-09-26 16:46:58.308738
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e451ec8b0431"
down_revision: str | Sequence[str] | None = "e7c45a74a1e2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "map_versions",
        sa.Column(
            "build_warnings",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("map_versions", "build_warnings")
