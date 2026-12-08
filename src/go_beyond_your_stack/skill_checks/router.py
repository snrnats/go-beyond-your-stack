from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Path, Query, Response, status

from go_beyond_your_stack.clock import NowDep
from go_beyond_your_stack.db import SessionDep
from go_beyond_your_stack.pagination import DEFAULT_LIMIT, MAX_LIMIT, Page
from go_beyond_your_stack.skill_checks.commands import start_skill_check
from go_beyond_your_stack.skill_checks.dependencies import CheckLengthDep
from go_beyond_your_stack.skill_checks.queries import list_skill_checks, read_skill_check
from go_beyond_your_stack.skill_checks.schemas import (
    SkillCheckStart,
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
    """The Skill Check with its questions, without answer keys or Rubrics (V7)."""
    return await read_skill_check(session, user_id, check_id)
