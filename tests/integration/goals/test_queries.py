from datetime import UTC, datetime

import pytest
from sqlalchemy import update

from go_beyond_your_stack.goals.commands import complete_step, set_adjustment, set_goal
from go_beyond_your_stack.goals.goal_adjustments import GoalAdjustment
from go_beyond_your_stack.goals.models import StepRow
from go_beyond_your_stack.goals.queries import increment_in_path

pytestmark = pytest.mark.anyio

# The tiny graph (tests/conftest.py): "backend-node" puts JavaScript (1) 1 and 2 in the path, and
# TypeScript (2) 1 with its two Topics, "ts-why" and "ts-types".
NOW = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
DONE = {"state": "done", "completion_source": "user", "completed_at": NOW}


async def in_path(sessions, user_id, skill: int, level: int) -> bool:
    async with sessions() as session:
        return await increment_in_path(session, user_id, skill, level)


async def new_goal(sessions, graph, user_id):
    async with sessions() as session:
        return await set_goal(session, graph, user_id, "backend-node", NOW)


async def mark_increment(sessions, goal_id, skill: int, level: int, **values) -> None:
    """Set the steps of one increment of a goal directly, without the step rules."""
    async with sessions.begin() as session:
        await session.execute(
            update(StepRow)
            .where(StepRow.goal_id == goal_id, StepRow.skill_id == skill, StepRow.level == level)
            .values(**values)
        )


async def test_a_user_with_no_active_goal_has_no_increment_in_their_path_v5(sessions, user_id):
    assert not await in_path(sessions, user_id, 1, 1)


async def test_only_the_increments_of_the_current_path_are_in_it_v5(sessions, skill_graph, user_id):
    await new_goal(sessions, skill_graph, user_id)

    assert await in_path(sessions, user_id, 1, 2)
    assert not await in_path(sessions, user_id, 1, 3)
    assert not await in_path(sessions, f"{user_id}-other", 1, 2)


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        pytest.param(DONE, True, id="done"),
        pytest.param({"state": "skipped"}, True, id="skipped"),
        pytest.param({"state": "obsolete"}, False, id="obsolete"),
    ],
)
async def test_an_increment_is_in_the_path_unless_its_steps_are_obsolete_v5(
    sessions, skill_graph, user_id, values, expected
):
    goal = await new_goal(sessions, skill_graph, user_id)

    await mark_increment(sessions, goal.id, 1, 1, **values)

    assert await in_path(sessions, user_id, 1, 1) is expected


async def test_the_path_of_an_archived_goal_doesnt_count_v5(sessions, skill_graph, user_id):
    await new_goal(sessions, skill_graph, user_id)
    current = await new_goal(sessions, skill_graph, user_id)

    await mark_increment(sessions, current.id, 1, 1, state="obsolete")

    assert not await in_path(sessions, user_id, 1, 1)


async def test_an_increment_with_a_done_step_stays_in_the_path_when_its_other_steps_go_obsolete_v5(
    sessions, skill_graph, user_id
):
    goal = await new_goal(sessions, skill_graph, user_id)
    why = next(step for step in goal.steps if step.topic and step.topic.id == "ts-why")
    async with sessions() as session:
        await complete_step(session, skill_graph, user_id, "current", why.id, NOW)

    async with sessions() as session:
        exclusion = GoalAdjustment(2, "exclusion")
        excluded = await set_adjustment(session, skill_graph, user_id, "current", exclusion)

    assert {step.topic.id: step.state for step in excluded.steps if step.topic} == {
        "ts-why": "done",
        "ts-types": "obsolete",
    }
    assert await in_path(sessions, user_id, 2, 1)
    assert not await in_path(sessions, user_id, 2, 2)
