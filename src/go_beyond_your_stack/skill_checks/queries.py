from collections.abc import Sequence
from uuid import UUID

from pydantic import AwareDatetime, BaseModel
from sqlalchemy import Row, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from go_beyond_your_stack.pagination import Page, decode_cursor, encode_cursor
from go_beyond_your_stack.problems import ProblemError
from go_beyond_your_stack.skill_checks.grading import CriterionResult
from go_beyond_your_stack.skill_checks.models import (
    QuestionRow,
    SkillCheckQuestionRow,
    SkillCheckRow,
)
from go_beyond_your_stack.skill_checks.questions import MultipleChoice, Option, Rubric
from go_beyond_your_stack.skill_checks.schemas import (
    CriterionResultView,
    ExplainBackQuestionView,
    ExplainBackResultView,
    MultipleChoiceQuestionView,
    MultipleChoiceResultView,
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
    SkillCheckRow.score,
    SkillCheckRow.verdict,
)
# The statuses of a Skill Check whose answers were never submitted: its questions have no result.
_UNSUBMITTED = frozenset({"in_progress", "abandoned"})


class _HistoryPosition(BaseModel):
    """The sort key of a Skill Check in the history, carried by the cursor."""

    started_at: AwareDatetime
    id: UUID


async def read_skill_check(session: AsyncSession, user_id: str, check_id: UUID) -> SkillCheckView:
    """One of the user's Skill Checks with its questions in the order served, never saying
    which questions are repeats (V7).

    Until the answers are submitted it has no answer keys, Rubrics or misconceptions (V7).
    From then on each question has its result (V15): an MC one at once, an EB one its Criteria
    when it is graded. `score` and `verdict` come with `graded`.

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
        select(
            QuestionRow.id,
            QuestionRow.kind,
            QuestionRow.prompt,
            QuestionRow.content,
            SkillCheckQuestionRow.chosen_option,
            SkillCheckQuestionRow.answer_text,
            SkillCheckQuestionRow.criteria,
        )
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
        score=check.score,
        verdict=check.verdict,
        questions=[
            _question_view(question, submitted=check.status not in _UNSUBMITTED)
            for question in questions
        ],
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


def _question_view(question: Row, *, submitted: bool) -> QuestionView:
    """V7: the prompt, and for an MC question the texts of its options in their stored order;
    with the question's result once the answers are `submitted` (V15).
    """
    if question.kind == "mc":
        options = MultipleChoice.model_validate(question.content).options
        return MultipleChoiceQuestionView(
            id=question.id,
            kind="mc",
            prompt=question.prompt,
            options=[option.text for option in options],
            result=_multiple_choice_result(question, options) if submitted else None,
        )
    return ExplainBackQuestionView(
        id=question.id,
        kind="eb",
        prompt=question.prompt,
        result=_explain_back_result(question) if submitted else None,
    )


def _multiple_choice_result(question: Row, options: Sequence[Option]) -> MultipleChoiceResultView:
    chosen = question.chosen_option
    return MultipleChoiceResultView(
        chosen=chosen,
        correct=next(index for index, option in enumerate(options) if option.correct),
        misconception=options[chosen].misconception if chosen is not None else None,
    )


def _explain_back_result(question: Row) -> ExplainBackResultView:
    """The answer, and once it is graded each Criterion of the Rubric with its result."""
    if question.criteria is None:
        return ExplainBackResultView(answer=question.answer_text, criteria=None)
    rubric = {
        criterion.id: criterion for criterion in Rubric.model_validate(question.content).criteria
    }
    results = [CriterionResult.model_validate(result) for result in question.criteria]
    return ExplainBackResultView(
        answer=question.answer_text,
        criteria=[
            CriterionResultView(
                id=result.id,
                text=rubric[result.id].text,
                points=rubric[result.id].points,
                result=result.result,
                evidence=result.evidence,
                reason=result.reason,
            )
            for result in results
        ],
    )
