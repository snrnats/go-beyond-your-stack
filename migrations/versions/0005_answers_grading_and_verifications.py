"""Submitted answers and their grading in the check log, and Verifications.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "verifications",
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("skill_id", sa.Integer(), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("level BETWEEN 1 AND 4", name=op.f("ck_verifications_level")),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_verifications_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", "skill_id", "level", name=op.f("pk_verifications")),
    )

    op.add_column("skill_checks", sa.Column("score", sa.Float(), nullable=True))
    op.add_column("skill_checks", sa.Column("verdict", sa.Text(), nullable=True))
    # No skill check was graded or pending before these columns: the default fills the rows
    # there are, and the service sets both from then on.
    for flag in ("grading_review", "pending_fallback"):
        op.add_column(
            "skill_checks",
            sa.Column(flag, sa.Boolean(), nullable=False, server_default=sa.false()),
        )
        op.alter_column("skill_checks", flag, server_default=None)
    op.create_check_constraint(
        op.f("ck_skill_checks_verdict"), "skill_checks", "verdict IN ('pass', 'fail')"
    )
    op.create_check_constraint(
        op.f("ck_skill_checks_score"), "skill_checks", "score BETWEEN 0 AND 1"
    )
    op.create_check_constraint(
        op.f("ck_skill_checks_result"),
        "skill_checks",
        "(status = 'graded') = (score IS NOT NULL) AND (score IS NULL) = (verdict IS NULL)",
    )

    op.add_column("skill_check_questions", sa.Column("chosen_option", sa.Integer(), nullable=True))
    op.add_column("skill_check_questions", sa.Column("answer_text", sa.Text(), nullable=True))
    op.add_column("skill_check_questions", sa.Column("score", sa.Float(), nullable=True))
    op.add_column(
        "skill_check_questions",
        sa.Column("criteria", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column(
        "skill_check_questions",
        sa.Column("overridden_criteria", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column("skill_check_questions", sa.Column("grader_retries", sa.Integer(), nullable=True))
    op.create_check_constraint(
        op.f("ck_skill_check_questions_chosen_option"),
        "skill_check_questions",
        "chosen_option BETWEEN 0 AND 3",
    )
    op.create_check_constraint(
        op.f("ck_skill_check_questions_answer"),
        "skill_check_questions",
        "chosen_option IS NULL OR answer_text IS NULL",
    )
    op.create_check_constraint(
        op.f("ck_skill_check_questions_score"), "skill_check_questions", "score BETWEEN 0 AND 1"
    )


def downgrade() -> None:
    for constraint in ("score", "answer", "chosen_option"):
        op.drop_constraint(
            op.f(f"ck_skill_check_questions_{constraint}"), "skill_check_questions", type_="check"
        )
    for column in (
        "grader_retries",
        "overridden_criteria",
        "criteria",
        "score",
        "answer_text",
        "chosen_option",
    ):
        op.drop_column("skill_check_questions", column)

    for constraint in ("result", "score", "verdict"):
        op.drop_constraint(op.f(f"ck_skill_checks_{constraint}"), "skill_checks", type_="check")
    for column in ("pending_fallback", "grading_review", "verdict", "score"):
        op.drop_column("skill_checks", column)

    op.drop_table("verifications")
