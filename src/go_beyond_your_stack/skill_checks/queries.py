from typing import Any
from uuid import UUID

from pydantic import AwareDatetime, BaseModel
from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from go_beyond_your_stack.pagination import Page, decode_cursor, encode_cursor
from go_beyond_your_stack.problems import ProblemError
from go_beyond_your_stack.skill_checks.models import (
    QuestionRow,
    SkillCheckQuestionRow,
    SkillCheckRow,
)
from go_beyond_your_stack.skill_checks.questions import MultipleChoice, QuestionKind
from go_beyond_your_stack.skill_checks.schemas import (
    ExplainBackQuestionView,
    MultipleChoiceQuestionView,
    QuestionView,
    SkillCheckSummaryView,
    SkillCheckView,
)

_SUMMARY = (
    SkillCheckRow.id,
    SkillCheckRow.skill_id.label("skill"),
    SkillCheckRow.level,
    SkillCheckRow.status,
    SkillCheckRow.started_at,
)


class _HistoryPosition(BaseModel):
    """The sort key of a Skill Check in the history, carried by the cursor."""

    started_at: AwareDatetime
    id: UUID


async def read_skill_check(session: AsyncSession, user_id: str, check_id: UUID) -> SkillCheckView:
    """One of the user's Skill Checks with its questions in the order served, without answer
    keys, Rubrics or misconceptions, and without saying which questions are repeats (V7).

    Raises `404 not-found` for an id that isn't one of the user's Skill Checks.
    """
    check = (
        await session.execute(
            select(*_SUMMARY).where(SkillCheckRow.user_id == user_id, SkillCheckRow.id == check_id)
        )
    ).one_or_none()
    if check is None:
        raise ProblemError(code="not-found", detail=f"Skill check {check_id} not found")
    questions = await session.execute(
        select(QuestionRow.id, QuestionRow.kind, QuestionRow.prompt, QuestionRow.content)
        .join(SkillCheckQuestionRow, SkillCheckQuestionRow.question_id == QuestionRow.id)
        .where(SkillCheckQuestionRow.check_id == check_id)
        .order_by(SkillCheckQuestionRow.position)
    )
    return SkillCheckView(
        id=check.id,
        skill=check.skill,
        level=check.level,
        status=check.status,
        started_at=check.started_at,
        questions=[_question_view(*question) for question in questions],
    )


async def list_skill_checks(
    session: AsyncSession,
    user_id: str,
    skill: int | None,
    level: int | None,
    limit: int,
    cursor: str | None = None,
) -> Page[SkillCheckSummaryView]:
    """A page of the user's Skill Check history, newest first: by start time, then id
    (api.md §2.1). `skill` and `level` each narrow it when given. Empty for a user id never seen.

    The order is keyset-based, so a Skill Check started between two page reads neither shifts
    nor repeats an item. Raises `400 invalid-cursor` for a cursor that is malformed or was
    issued for other filters.
    """
    filters = {"skill": skill, "level": level}
    query = (
        select(*_SUMMARY)
        .where(SkillCheckRow.user_id == user_id)
        .order_by(SkillCheckRow.started_at.desc(), SkillCheckRow.id.desc())
        .limit(limit + 1)
    )
    if skill is not None:
        query = query.where(SkillCheckRow.skill_id == skill)
    if level is not None:
        query = query.where(SkillCheckRow.level == level)
    if cursor is not None:
        after = decode_cursor(cursor, filters, _HistoryPosition)
        query = query.where(
            tuple_(SkillCheckRow.started_at, SkillCheckRow.id) < tuple_(after.started_at, after.id)
        )
    rows = (await session.execute(query)).all()
    items = [
        SkillCheckSummaryView.model_validate(row, from_attributes=True) for row in rows[:limit]
    ]
    next_cursor = None
    if len(rows) > limit:
        last = items[-1]
        next_cursor = encode_cursor(
            filters, _HistoryPosition(started_at=last.started_at, id=last.id)
        )
    return Page(items=items, next_cursor=next_cursor)


def _question_view(
    question_id: UUID, kind: QuestionKind, prompt: str, content: dict[str, Any]
) -> QuestionView:
    """V7: the prompt, and for an MC question the texts of its options in their stored order."""
    if kind == "mc":
        options = MultipleChoice.model_validate(content).options
        return MultipleChoiceQuestionView(
            id=question_id, kind="mc", prompt=prompt, options=[option.text for option in options]
        )
    return ExplainBackQuestionView(id=question_id, kind="eb", prompt=prompt)
