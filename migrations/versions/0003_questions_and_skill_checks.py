"""The Question Bank, skill checks and the questions they served.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "questions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("skill_id", sa.Integer(), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("content", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("level BETWEEN 1 AND 4", name=op.f("ck_questions_level")),
        sa.CheckConstraint("kind IN ('mc', 'eb')", name=op.f("ck_questions_kind")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_questions")),
    )
    op.create_index("ix_questions_skill_id_level_kind", "questions", ["skill_id", "level", "kind"])

    op.create_table(
        "skill_checks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("skill_id", sa.Integer(), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("level BETWEEN 1 AND 4", name=op.f("ck_skill_checks_level")),
        sa.CheckConstraint(
            "status IN ('in_progress', 'grading', 'pending', 'graded', 'abandoned')",
            name=op.f("ck_skill_checks_status"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_skill_checks_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_skill_checks")),
    )
    op.create_index(
        "uq_skill_checks_user_id_skill_id_level_in_progress",
        "skill_checks",
        ["user_id", "skill_id", "level"],
        unique=True,
        postgresql_where=sa.text("status = 'in_progress'"),
    )
    op.create_index(
        "ix_skill_checks_user_id_started_at_id", "skill_checks", ["user_id", "started_at", "id"]
    )

    op.create_table(
        "skill_check_questions",
        sa.Column("check_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("question_id", sa.Uuid(), nullable=False),
        sa.Column("repeat", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(
            ["check_id"],
            ["skill_checks.id"],
            name=op.f("fk_skill_check_questions_check_id_skill_checks"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["question_id"],
            ["questions.id"],
            name=op.f("fk_skill_check_questions_question_id_questions"),
        ),
        sa.PrimaryKeyConstraint("check_id", "position", name=op.f("pk_skill_check_questions")),
        sa.UniqueConstraint(
            "check_id", "question_id", name="uq_skill_check_questions_check_id_question_id"
        ),
    )


def downgrade() -> None:
    op.drop_table("skill_check_questions")
    op.drop_table("skill_checks")
    op.drop_table("questions")
