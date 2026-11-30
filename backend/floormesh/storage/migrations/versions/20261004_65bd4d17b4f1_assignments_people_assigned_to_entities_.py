"""assignments: people assigned to entities and places, with their revisions (ADR-0041)

Revision ID: 65bd4d17b4f1
Revises: b8857849f683
Create Date: 2026-10-04 07:53:06.009164
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "65bd4d17b4f1"
down_revision: str | Sequence[str] | None = "b8857849f683"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The revisions outlive their assignment (no foreign key to it), not their person.
    op.create_table(
        "assignment_revisions",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("assignment_id", sa.UUID(), nullable=False),
        sa.Column("person_id", sa.UUID(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("change", sa.String(length=16), nullable=False),
        sa.Column("data", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("by", sa.String(length=200), nullable=True),
        sa.CheckConstraint(
            "change IN ('created', 'changed', 'ended')",
            name=op.f("ck_assignment_revisions_change_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["person_id"],
            ["people.id"],
            name=op.f("fk_assignment_revisions_person_id_people"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_assignment_revisions")),
    )
    op.create_index(
        op.f("ix_assignment_revisions_assignment_id_revision"),
        "assignment_revisions",
        ["assignment_id", "revision"],
        unique=False,
    )
    op.create_table(
        "assignments",
        sa.Column("id", sa.UUID(), server_default=sa.text("uuidv7()"), nullable=False),
        sa.Column("workspace_id", sa.String(length=64), nullable=False),
        sa.Column("person_id", sa.UUID(), nullable=False),
        sa.Column("target_kind", sa.String(length=16), nullable=False),
        sa.Column("target_id", sa.String(length=128), nullable=False),
        sa.Column("shift", sa.String(length=128), nullable=True),
        sa.Column("day", sa.Date(), nullable=True),
        sa.Column("starts_at", postgresql.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("ends_at", postgresql.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("source", sa.String(length=128), nullable=False),
        sa.Column("external_id", sa.String(length=128), nullable=True),
        sa.Column("revision", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("updated_by", sa.String(length=200), nullable=True),
        sa.Column(
            "created_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            postgresql.TIMESTAMP(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "target_kind IN ('entity', 'place')", name=op.f("ck_assignments_target_kind_valid")
        ),
        sa.CheckConstraint(
            "(shift IS NULL) = (day IS NULL)", name=op.f("ck_assignments_shift_has_day")
        ),
        sa.CheckConstraint(
            "ends_at IS NULL OR ends_at > starts_at", name=op.f("ck_assignments_ends_after_start")
        ),
        sa.ForeignKeyConstraint(
            ["person_id"],
            ["people.id"],
            name=op.f("fk_assignments_person_id_people"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_assignments_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_assignments")),
        sa.UniqueConstraint(
            "workspace_id",
            "source",
            "external_id",
            name=op.f("uq_assignments_workspace_id_source_external_id"),
        ),
    )
    op.create_index(op.f("ix_assignments_starts_at"), "assignments", ["starts_at"], unique=False)
    op.create_index(
        op.f("ix_assignments_target_kind_target_id_starts_at"),
        "assignments",
        ["target_kind", "target_id", "starts_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_assignments_target_kind_target_id_starts_at"), table_name="assignments")
    op.drop_index(op.f("ix_assignments_starts_at"), table_name="assignments")
    op.drop_table("assignments")
    op.drop_index(
        op.f("ix_assignment_revisions_assignment_id_revision"), table_name="assignment_revisions"
    )
    op.drop_table("assignment_revisions")
