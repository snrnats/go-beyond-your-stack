"""Transaction scripts for skill checks: each takes the user lock first (architecture
decision 3).
"""

from collections import defaultdict
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from go_beyond_your_stack.goals.queries import increment_in_path
from go_beyond_your_stack.problems import ProblemError, validation_failed
from go_beyond_your_stack.skill_checks.models import (
    QuestionRow,
    SkillCheckQuestionRow,
    SkillCheckRow,
)
from go_beyond_your_stack.skill_checks.queries import read_skill_check
from go_beyond_your_stack.skill_checks.questions import (
    CheckLength,
    NoQuestionsError,
    QuestionKind,
    select_questions,
)
from go_beyond_your_stack.skill_checks.schemas import SkillCheckView
from go_beyond_your_stack.skill_checks.skill_check import abandon
from go_beyond_your_stack.skill_graph.graph import SkillGraph
from go_beyond_your_stack.users.commands import lock_user


async def start_skill_check(
    session: AsyncSession,
    graph: SkillGraph,
    check_length: CheckLength,
    user_id: str,
    skill_id: int,
    level: int,
    now: datetime,
) -> SkillCheckView:
    """Start a Skill Check for the increment `(skill_id, level)` with questions from the
    Question Bank (V5, V6), and abandon the one the user has open for that increment (V8).

    Raises `422 validation-failed` for a skill that isn't in the Skill Graph, `409 not-in-path`
    for an increment with no step in the user's current path that isn't obsolete (V5), and
    `409 no-questions` when the bank is short of questions for it (V6). Nothing is saved then,
    and the open Skill Check stays open.
    """
    if graph.skill(skill_id) is None:
        raise validation_failed([{"detail": f"Unknown skill id {skill_id}", "pointer": "/skill"}])
    async with session.begin():
        await lock_user(session, user_id)
        if not await increment_in_path(session, user_id, skill_id, level):
            detail = f"Increment ({skill_id}, {level}) is not in the user's current path"
            raise ProblemError(code="not-in-path", detail=detail)
        try:
            selected = select_questions(
                await _bank(session, skill_id, level),
                await _last_served(session, user_id, skill_id, level),
                check_length,
            )
        except NoQuestionsError as error:
            raise ProblemError(code=error.code, detail=error.detail) from error
        await _abandon_open_check(session, user_id, skill_id, level)
        check = SkillCheckRow(
            id=uuid4(),
            user_id=user_id,
            skill_id=skill_id,
            level=level,
            status="in_progress",
            started_at=now,
        )
        session.add(check)
        # Saved before its log: the unit of work doesn't order the two tables by itself.
        await session.flush()
        session.add_all(
            SkillCheckQuestionRow(
                check_id=check.id,
                position=position,
                question_id=question.id,
                repeat=question.repeat,
            )
            for position, question in enumerate(selected)
        )
        return await read_skill_check(session, user_id, check.id)


async def _bank(session: AsyncSession, skill_id: int, level: int) -> dict[QuestionKind, list[UUID]]:
    """The ids of the increment's questions in the Question Bank, by kind."""
    rows = await session.execute(
        select(QuestionRow.kind, QuestionRow.id).where(
            QuestionRow.skill_id == skill_id, QuestionRow.level == level
        )
    )
    bank: defaultdict[QuestionKind, list[UUID]] = defaultdict(list)
    for kind, question_id in rows:
        bank[kind].append(question_id)
    return bank


async def _last_served(
    session: AsyncSession, user_id: str, skill_id: int, level: int
) -> dict[UUID, datetime]:
    """V6: for each of the increment's questions the user was served, when the latest Skill
    Check that served it started. A check counts whatever its status.
    """
    rows = await session.execute(
        select(SkillCheckQuestionRow.question_id, func.max(SkillCheckRow.started_at))
        .join(SkillCheckRow, SkillCheckQuestionRow.check_id == SkillCheckRow.id)
        .where(
            SkillCheckRow.user_id == user_id,
            SkillCheckRow.skill_id == skill_id,
            SkillCheckRow.level == level,
        )
        .group_by(SkillCheckQuestionRow.question_id)
    )
    return dict(rows.all())


async def _abandon_open_check(
    session: AsyncSession, user_id: str, skill_id: int, level: int
) -> None:
    """V8: mark the user's `in_progress` Skill Check for the increment, if any, `abandoned`."""
    open_check = await session.scalar(
        select(SkillCheckRow).where(
            SkillCheckRow.user_id == user_id,
            SkillCheckRow.skill_id == skill_id,
            SkillCheckRow.level == level,
            SkillCheckRow.status == "in_progress",
        )
    )
    if open_check is not None:
        open_check.status = abandon(open_check.status)
        # Saved before the new check is: the unique index allows one open check at a time.
        await session.flush()
