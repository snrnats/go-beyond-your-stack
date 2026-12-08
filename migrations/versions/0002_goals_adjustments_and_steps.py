"""Goals with their adjustments and the steps of their paths.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "goals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("template_id", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("graph_version", sa.Text(), nullable=False),
        sa.Column("gap", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('active', 'archived')", name=op.f("ck_goals_status")),
        sa.CheckConstraint("revision >= 1", name=op.f("ck_goals_revision")),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_goals_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_goals")),
    )
    op.create_index(
        "uq_goals_user_id_active",
        "goals",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )
    op.create_index("ix_goals_user_id_created_at", "goals", ["user_id", "created_at"])

    op.create_table(
        "goal_adjustments",
        sa.Column("goal_id", sa.Uuid(), nullable=False),
        sa.Column("skill_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("level", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "(kind = 'addition' AND level IS NOT NULL AND level BETWEEN 1 AND 4)"
            " OR (kind = 'exclusion' AND level IS NULL)",
            name=op.f("ck_goal_adjustments_kind_level"),
        ),
        sa.ForeignKeyConstraint(
            ["goal_id"],
            ["goals.id"],
            name=op.f("fk_goal_adjustments_goal_id_goals"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("goal_id", "skill_id", name=op.f("pk_goal_adjustments")),
    )

    op.create_table(
        "steps",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("goal_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("skill_id", sa.Integer(), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("topic_id", sa.Text(), nullable=True),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("completion_source", sa.Text(), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completion_note", sa.Text(), nullable=True),
        sa.CheckConstraint("level BETWEEN 1 AND 4", name=op.f("ck_steps_level")),
        sa.CheckConstraint(
            "state IN ('todo', 'done', 'skipped', 'obsolete')", name=op.f("ck_steps_state")
        ),
        sa.CheckConstraint(
            "completion_source IN ('user', 'check')", name=op.f("ck_steps_completion_source")
        ),
        sa.CheckConstraint(
            "(state = 'done') = (completion_source IS NOT NULL AND completed_at IS NOT NULL)",
            name=op.f("ck_steps_completion"),
        ),
        sa.CheckConstraint(
            "completion_source IS NOT NULL OR (completed_at IS NULL AND completion_note IS NULL)",
            name=op.f("ck_steps_completion_fields"),
        ),
        sa.ForeignKeyConstraint(
            ["goal_id"], ["goals.id"], name=op.f("fk_steps_goal_id_goals"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_steps")),
    )
    op.create_index("ix_steps_goal_id_position", "steps", ["goal_id", "position"])


def downgrade() -> None:
    op.drop_table("steps")
    op.drop_table("goal_adjustments")
    op.drop_table("goals")
