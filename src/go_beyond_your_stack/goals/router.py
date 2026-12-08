from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Path, Response, status

from go_beyond_your_stack.clock import NowDep
from go_beyond_your_stack.db import SessionDep
from go_beyond_your_stack.goals.commands import delete_adjustment, set_adjustment, set_goal
from go_beyond_your_stack.goals.goal_adjustments import GoalAdjustment
from go_beyond_your_stack.goals.queries import (
    GoalRef,
    list_goal_templates,
    list_goals,
    read_goal,
)
from go_beyond_your_stack.goals.schemas import (
    AdjustmentChange,
    GoalCreate,
    GoalSummaryView,
    GoalTemplateView,
    GoalView,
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
