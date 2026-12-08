from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from go_beyond_your_stack.db import Base
from go_beyond_your_stack.skill_checks.questions import QuestionKind
from go_beyond_your_stack.skill_checks.skill_check import SkillCheckStatus


class QuestionRow(Base):
    """A Question of the Question Bank, shared by every user.

    `content` is a `MultipleChoice` for an `mc` question and a `Rubric` for an `eb` one
    (`questions.py`).
    """

    __tablename__ = "questions"
    __table_args__ = (
        CheckConstraint("level BETWEEN 1 AND 4", name="level"),
        CheckConstraint("kind IN ('mc', 'eb')", name="kind"),
        Index("ix_questions_skill_id_level_kind", "skill_id", "level", "kind"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    skill_id: Mapped[int] = mapped_column(Integer)
    level: Mapped[int] = mapped_column(Integer)
    kind: Mapped[QuestionKind] = mapped_column(Text)
    prompt: Mapped[str] = mapped_column(Text)
    content: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SkillCheckRow(Base):
    """A user's Skill Check: one sitting for the increment `(skill_id, level)`."""

    __tablename__ = "skill_checks"
    __table_args__ = (
        CheckConstraint("level BETWEEN 1 AND 4", name="level"),
        CheckConstraint(
            "status IN ('in_progress', 'grading', 'pending', 'graded', 'abandoned')",
            name="status",
        ),
        # V8: at most one unfinished skill check per user and increment.
        Index(
            "uq_skill_checks_user_id_skill_id_level_in_progress",
            "user_id",
            "skill_id",
            "level",
            unique=True,
            postgresql_where=text("status = 'in_progress'"),
        ),
        # The history order: newest first, by start time and then id (api.md §2.1).
        Index("ix_skill_checks_user_id_started_at_id", "user_id", "started_at", "id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    user_id: Mapped[str] = mapped_column(Text, ForeignKey("users.id", ondelete="CASCADE"))
    skill_id: Mapped[int] = mapped_column(Integer)
    level: Mapped[int] = mapped_column(Integer)
    status: Mapped[SkillCheckStatus] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SkillCheckQuestionRow(Base):
    """The check log: one row per question a Skill Check served, in the order served.

    `repeat` marks a question the user had already been served in an earlier check (V6).
    """

    __tablename__ = "skill_check_questions"
    __table_args__ = (
        # V6: a question never appears twice in one skill check.
        UniqueConstraint(
            "check_id", "question_id", name="uq_skill_check_questions_check_id_question_id"
        ),
    )

    check_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("skill_checks.id", ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[int] = mapped_column(Integer, primary_key=True)
    question_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("questions.id"))
    repeat: Mapped[bool] = mapped_column(Boolean)
