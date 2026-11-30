"""FloorMesh's own certificate as an OPC UA application (ADR-0054).

Revision ID: 7dbd5f779cf6
Revises: eb8cf4f9daee
Create Date: 2026-10-11 06:24:35.757411
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "7dbd5f779cf6"
down_revision: str | Sequence[str] | None = "eb8cf4f9daee"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "application_certificates",
        sa.Column("purpose", sa.String(length=32), nullable=False),
        sa.Column("application_uri", sa.String(length=512), nullable=False),
        sa.Column("certificate", sa.LargeBinary(), nullable=False),
        sa.Column("private_key", sa.LargeBinary(), nullable=False),
        sa.Column(
            "created_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("purpose", name=op.f("pk_application_certificates")),
    )


def downgrade() -> None:
    op.drop_table("application_certificates")
