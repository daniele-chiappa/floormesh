"""The language each user chose for the interface (ADR-0074).

Revision ID: a7d3e9c41f20
Revises: 5c2f7a9e1b44
Create Date: 2026-11-23 09:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a7d3e9c41f20"
down_revision: str | Sequence[str] | None = "5c2f7a9e1b44"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("locale", sa.String(length=16), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "locale")
