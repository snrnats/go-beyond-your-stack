from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, Text, Uuid, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from go_beyond_your_stack.db import Base
from go_beyond_your_stack.goals.goal_adjustments import AdjustmentKind
from go_beyond_your_stack.goals.steps import CompletionSource, StepState

type GoalStatus = Literal["active", "archived"]


class GoalRow(Base):
    """A user's Goal, made from a Goal Template, with the current revision of its path (ADR 2).

    `gap` is the gap the current revision was built from (the `gap` of the Goal view, without
    the adjustments), so an archived goal reads back as it was.
    """

    __tablename__ = "goals"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'archived')", name="status"),
        CheckConstraint("revision >= 1", name="revision"),
        # P4: at most one active goal per user.
        Index(
            "uq_goals_user_id_active",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
        Index("ix_goals_user_id_created_at", "user_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    user_id: Mapped[str] = mapped_column(Text, ForeignKey("users.id", ondelete="CASCADE"))
    template_id: Mapped[str] = mapped_column(Text)
    status: Mapped[GoalStatus] = mapped_column(Text)
    revision: Mapped[int] = mapped_column(Integer)
    graph_version: Mapped[str] = mapped_column(Text)
    gap: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class GoalAdjustmentRow(Base):
    """A Goal Adjustment; at most one per skill and goal (G5)."""

    __tablename__ = "goal_adjustments"
    __table_args__ = (
        CheckConstraint(
            "(kind = 'addition' AND level IS NOT NULL AND level BETWEEN 1 AND 4)"
            " OR (kind = 'exclusion' AND level IS NULL)",
            name="kind_level",
        ),
    )

    goal_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("goals.id", ondelete="CASCADE"), primary_key=True
    )
    skill_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[AdjustmentKind] = mapped_column(Text)
    level: Mapped[int | None] = mapped_column(Integer)


class StepRow(Base):
    """A Step of a goal's path, updated in place with a stable id (ADR 2).

    `position` orders the path, with the obsolete steps after it. A `done` step has a
    completion; no other step has one.
    """

    __tablename__ = "steps"
    __table_args__ = (
        CheckConstraint("level BETWEEN 1 AND 4", name="level"),
        CheckConstraint("state IN ('todo', 'done', 'skipped', 'obsolete')", name="state"),
        CheckConstraint("completion_source IN ('user', 'check')", name="completion_source"),
        CheckConstraint(
            "(state = 'done') = (completion_source IS NOT NULL AND completed_at IS NOT NULL)",
            name="completion",
        ),
        CheckConstraint(
            "completion_source IS NOT NULL OR (completed_at IS NULL AND completion_note IS NULL)",
            name="completion_fields",
        ),
        Index("ix_steps_goal_id_position", "goal_id", "position"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    goal_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("goals.id", ondelete="CASCADE"))
    position: Mapped[int] = mapped_column(Integer)
    skill_id: Mapped[int] = mapped_column(Integer)
    level: Mapped[int] = mapped_column(Integer)
    topic_id: Mapped[str | None] = mapped_column(Text)
    state: Mapped[StepState] = mapped_column(Text)
    completion_source: Mapped[CompletionSource | None] = mapped_column(Text)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completion_note: Mapped[str | None] = mapped_column(Text)
