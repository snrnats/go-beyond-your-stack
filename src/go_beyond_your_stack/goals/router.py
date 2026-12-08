from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Path, Query, Response, status

from go_beyond_your_stack.clock import NowDep
from go_beyond_your_stack.db import SessionDep
from go_beyond_your_stack.goals.commands import (
    complete_step,
    delete_adjustment,
    reopen_step,
    set_adjustment,
    set_goal,
    skip_step,
)
from go_beyond_your_stack.goals.goal_adjustments import GoalAdjustment
from go_beyond_your_stack.goals.queries import (
    GoalRef,
    list_goal_templates,
    list_goals,
    read_goal,
    read_next,
)
from go_beyond_your_stack.goals.schemas import (
    AdjustmentChange,
    GoalCreate,
    GoalSummaryView,
    GoalTemplateView,
    GoalView,
    NextView,
    StepCompletion,
)
from go_beyond_your_stack.problems import validation_failed
from go_beyond_your_stack.skill_graph.dependencies import SkillGraphDep
from go_beyond_your_stack.users.dependencies import UserIdPath

goal_templates_router = APIRouter(prefix="/goal-templates", tags=["user goals"])
router = APIRouter(prefix="/users/{userId}/goals", tags=["user goals"])


def goal_ref(goal_id: str) -> GoalRef:
    """`{goalId}`: a goal's UUID, or `current` for the active goal (api.md §3.3)."""
    if goal_id == "current":
        return "current"
    try:
        return UUID(goal_id)
    except ValueError:
        detail = "Must be a goal id (a UUID) or 'current'"
        raise validation_failed([{"detail": detail, "parameter": "goalId"}]) from None


@goal_templates_router.get("")
def read_goal_templates(graph: SkillGraphDep) -> list[GoalTemplateView]:
    """Goal Templates with their Target Profiles (§1)."""
    return list_goal_templates(graph)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_goal(
    user_id: UserIdPath,
    body: GoalCreate,
    response: Response,
    session: SessionDep,
    graph: SkillGraphDep,
    now: NowDep,
) -> GoalView:
    """A new active goal from a Goal Template; the old one is archived (P4, C12)."""
    goal = await set_goal(session, graph, user_id, body.template_id, now)
    response.headers["Location"] = f"/users/{user_id}/goals/{goal.id}"
    return goal


@router.get("")
async def read_goals(user_id: UserIdPath, session: SessionDep) -> list[GoalSummaryView]:
    """The user's active and archived goals, newest first."""
    return await list_goals(session, user_id)


@router.get("/{goalId}")
async def read_one_goal(
    user_id: UserIdPath,
    goal_id: Annotated[str, Path(alias="goalId")],
    session: SessionDep,
    graph: SkillGraphDep,
) -> GoalView:
    """The goal with its gap and path (§3, §4); `current` is the active goal."""
    return await read_goal(session, graph, user_id, goal_ref(goal_id))


@router.put("/{goalId}/adjustments/{skillId}")
async def put_adjustment(
    user_id: UserIdPath,
    goal_id: Annotated[str, Path(alias="goalId")],
    skill_id: Annotated[int, Path(alias="skillId")],
    body: AdjustmentChange,
    session: SessionDep,
    graph: SkillGraphDep,
) -> GoalView:
    """Add a skill to the goal, or exclude one, replacing its adjustment (G1, G2, G5)."""
    adjustment = GoalAdjustment(skill_id, body.kind, body.level)
    return await set_adjustment(session, graph, user_id, goal_ref(goal_id), adjustment)


@router.delete("/{goalId}/adjustments/{skillId}")
async def remove_adjustment(
    user_id: UserIdPath,
    goal_id: Annotated[str, Path(alias="goalId")],
    skill_id: Annotated[int, Path(alias="skillId")],
    session: SessionDep,
    graph: SkillGraphDep,
) -> GoalView:
    """Delete the goal's adjustment for a skill (G5)."""
    return await delete_adjustment(session, graph, user_id, goal_ref(goal_id), skill_id)


@router.post("/{goalId}/steps/{stepId}/complete")
async def post_complete(
    user_id: UserIdPath,
    goal_id: Annotated[str, Path(alias="goalId")],
    step_id: Annotated[UUID, Path(alias="stepId")],
    session: SessionDep,
    graph: SkillGraphDep,
    now: NowDep,
    body: StepCompletion | None = None,
) -> GoalView:
    """Mark a `todo` step done, with an optional note (C1, C4, C5)."""
    note = body.note if body else None
    return await complete_step(session, graph, user_id, goal_ref(goal_id), step_id, now, note)


@router.post("/{goalId}/steps/{stepId}/skip")
async def post_skip(
    user_id: UserIdPath,
    goal_id: Annotated[str, Path(alias="goalId")],
    step_id: Annotated[UUID, Path(alias="stepId")],
    session: SessionDep,
    graph: SkillGraphDep,
    now: NowDep,
) -> GoalView:
    """Skip a `todo` step, within the increment's skip limit (C2, C4, C5)."""
    return await skip_step(session, graph, user_id, goal_ref(goal_id), step_id, now)


@router.post("/{goalId}/steps/{stepId}/reopen")
async def post_reopen(
    user_id: UserIdPath,
    goal_id: Annotated[str, Path(alias="goalId")],
    step_id: Annotated[UUID, Path(alias="stepId")],
    session: SessionDep,
    graph: SkillGraphDep,
    now: NowDep,
) -> GoalView:
    """Move a `done` or `skipped` step back to `todo` (C3, C4, C5)."""
    return await reopen_step(session, graph, user_id, goal_ref(goal_id), step_id, now)


@router.get("/{goalId}/next")
async def get_next(
    user_id: UserIdPath,
    goal_id: Annotated[str, Path(alias="goalId")],
    session: SessionDep,
    graph: SkillGraphDep,
    now: NowDep,
    minutes: Annotated[int | None, Query(ge=1)] = None,
) -> NextView:
    """The next step(s) within an optional time budget, and the last activity (C7, C8)."""
    return await read_next(session, graph, user_id, goal_ref(goal_id), now, minutes)
