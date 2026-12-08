from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Path, Query, Response, status

from go_beyond_your_stack.clock import NowDep
from go_beyond_your_stack.db import SessionDep
from go_beyond_your_stack.pagination import DEFAULT_LIMIT, MAX_LIMIT, Page
from go_beyond_your_stack.skill_checks.answers import Answer
from go_beyond_your_stack.skill_checks.commands import start_skill_check, submit_skill_check
from go_beyond_your_stack.skill_checks.dependencies import CheckLengthDep, QueueGradingDep
from go_beyond_your_stack.skill_checks.queries import list_skill_checks, read_skill_check
from go_beyond_your_stack.skill_checks.schemas import (
    SkillCheckStart,
    SkillCheckSubmission,
    SkillCheckSummaryView,
    SkillCheckView,
)
from go_beyond_your_stack.skill_graph.dependencies import SkillGraphDep
from go_beyond_your_stack.users.dependencies import UserIdPath

router = APIRouter(prefix="/users/{userId}/skill-checks", tags=["user skill checks"])


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_skill_check(
    user_id: UserIdPath,
    body: SkillCheckStart,
    response: Response,
    session: SessionDep,
    graph: SkillGraphDep,
    check_length: CheckLengthDep,
    now: NowDep,
) -> SkillCheckView:
    """Start a Skill Check for an increment in the user's path; the open one for that increment
    is abandoned (V5-V8).
    """
    check = await start_skill_check(
        session, graph, check_length, user_id, body.skill, body.level, now
    )
    response.headers["Location"] = f"/users/{user_id}/skill-checks/{check.id}"
    return check


@router.get("")
async def read_skill_checks(
    user_id: UserIdPath,
    session: SessionDep,
    skill: int | None = None,
    level: Annotated[int | None, Query(ge=1, le=4)] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
    cursor: str | None = None,
) -> Page[SkillCheckSummaryView]:
    """The user's Skill Check history, newest first, for a skill and a level if given; empty
    for a new userId (History, api.md §2.1).
    """
    return await list_skill_checks(session, user_id, skill, level, limit, cursor)


@router.get("/{checkId}")
async def read_one_skill_check(
    user_id: UserIdPath,
    check_id: Annotated[UUID, Path(alias="checkId")],
    session: SessionDep,
) -> SkillCheckView:
    """The Skill Check with its questions, and once its answers are submitted their results:
    MC at once, then the Criteria, the score and the verdict (V7, V15).
    """
    return await read_skill_check(session, user_id, check_id)


@router.post("/{checkId}/submit", status_code=status.HTTP_202_ACCEPTED)
async def submit_answers(
    user_id: UserIdPath,
    check_id: Annotated[UUID, Path(alias="checkId")],
    body: SkillCheckSubmission,
    session: SessionDep,
    queue_grading: QueueGradingDep,
) -> SkillCheckView:
    """Submit the answers to an open Skill Check: the MC ones are scored at once, and grading
    goes on in the background; follow the Skill Check (V9, V15, V20).
    """
    answers = [Answer(answer.question, answer.option, answer.text) for answer in body.answers]
    return await submit_skill_check(session, queue_grading, user_id, check_id, answers)
