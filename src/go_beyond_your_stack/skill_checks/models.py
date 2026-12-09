from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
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
from go_beyond_your_stack.skill_checks.grading import Verdict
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
    """A user's Skill Check: one sitting for the increment `(skill_id, level)`.

    `score` and `verdict` are set when it is `graded`, and only then (V13, V14). The check log
    also keeps, never shown to the user: `grading_review`, set when the code overrode the
    grader on a question (V11), and `pending_fallback`, set when the check was ever `pending`
    (V20).
    """

    __tablename__ = "skill_checks"
    __table_args__ = (
        CheckConstraint("level BETWEEN 1 AND 4", name="level"),
        CheckConstraint(
            "status IN ('in_progress', 'grading', 'pending', 'graded', 'abandoned')",
            name="status",
        ),
        CheckConstraint("verdict IN ('pass', 'fail')", name="verdict"),
        CheckConstraint("score BETWEEN 0 AND 1", name="score"),
        CheckConstraint(
            "(status = 'graded') = (score IS NOT NULL) AND (score IS NULL) = (verdict IS NULL)",
            name="result",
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
    score: Mapped[float | None] = mapped_column(Float)
    verdict: Mapped[Verdict | None] = mapped_column(Text)
    grading_review: Mapped[bool] = mapped_column(Boolean, default=False)
    pending_fallback: Mapped[bool] = mapped_column(Boolean, default=False)


class SkillCheckQuestionRow(Base):
    """The check log: one row per question a Skill Check served, in the order served.

    `repeat` marks a question the user had already been served in an earlier check (V6). The
    answer is `chosen_option` for an MC question and `answer_text` for an EB one; both stay
    null for a question left unanswered. `score` is the question's score, from 0 to 1: null
    until the question has its result, which for an MC one is at the submit (V9).

    For an EB question the grading fills `criteria`, a list of `CriterionResult` after the
    code's checks; `overridden_criteria`, the ids of the Criteria the code overrode (V11); and
    `grader_retries`, how often the grader was asked again. An answer too short to grade has
    no grader retries (V12).
    """

    __tablename__ = "skill_check_questions"
    __table_args__ = (
        # V6: a question never appears twice in one skill check.
        UniqueConstraint(
            "check_id", "question_id", name="uq_skill_check_questions_check_id_question_id"
        ),
        CheckConstraint("chosen_option BETWEEN 0 AND 3", name="chosen_option"),
        CheckConstraint("chosen_option IS NULL OR answer_text IS NULL", name="answer"),
        CheckConstraint("score BETWEEN 0 AND 1", name="score"),
    )

    check_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("skill_checks.id", ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[int] = mapped_column(Integer, primary_key=True)
    question_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("questions.id"))
    repeat: Mapped[bool] = mapped_column(Boolean)
    chosen_option: Mapped[int | None] = mapped_column(Integer)
    answer_text: Mapped[str | None] = mapped_column(Text)
    score: Mapped[float | None] = mapped_column(Float)
    criteria: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    overridden_criteria: Mapped[list[str] | None] = mapped_column(JSONB)
    grader_retries: Mapped[int | None] = mapped_column(Integer)
