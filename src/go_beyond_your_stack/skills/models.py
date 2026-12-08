from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from go_beyond_your_stack.db import Base
from go_beyond_your_stack.skills.skill_entries import Source


class SkillEntryRow(Base):
    __tablename__ = "skill_entries"
    __table_args__ = (
        CheckConstraint("level BETWEEN 1 AND 4", name="level"),
        CheckConstraint("years >= 0", name="years"),
        CheckConstraint("source IN ('stated', 'path')", name="source"),
    )

    user_id: Mapped[str] = mapped_column(
        Text, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    skill_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    level: Mapped[int] = mapped_column(Integer)
    years: Mapped[int] = mapped_column(Integer)
    source: Mapped[Source] = mapped_column(Text)


class VerificationRow(Base):
    """A Verification: the user passed a Skill Check for `(skill_id, level)`, first at
    `verified_at`. It belongs to the user, not to a goal or a path (V16).
    """

    __tablename__ = "verifications"
    __table_args__ = (CheckConstraint("level BETWEEN 1 AND 4", name="level"),)

    user_id: Mapped[str] = mapped_column(
        Text, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    skill_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    level: Mapped[int] = mapped_column(Integer, primary_key=True)
    verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
