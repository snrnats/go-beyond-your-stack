from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from go_beyond_your_stack.goals.commands import set_adjustment, set_goal
from go_beyond_your_stack.goals.goal_adjustments import GoalAdjustment
from go_beyond_your_stack.goals.models import GoalAdjustmentRow, GoalRow, StepRow
from go_beyond_your_stack.skill_checks.commands import start_skill_check
from go_beyond_your_stack.skill_checks.models import SkillCheckQuestionRow, SkillCheckRow
from go_beyond_your_stack.skill_checks.questions import CheckLength
from go_beyond_your_stack.skills.commands import record_verification, update_skills
from go_beyond_your_stack.skills.models import SkillEntryRow, VerificationRow
from go_beyond_your_stack.skills.skill_entries import SkillChange
from go_beyond_your_stack.users.commands import erase_user, lock_existing_user, lock_user
from go_beyond_your_stack.users.models import UserRow
from tests.question_bank import check_graph_data, questions

pytestmark = pytest.mark.anyio

NOW = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)


@pytest.fixture
def graph_data() -> dict:
    """A Skill Graph of this test's own two skills (see `check_graph_data`): the erasure tests
    fill the Question Bank, which every user and test shares."""
    return check_graph_data()


async def test_lock_user_creates_the_user_once(sessions, user_id):
    for _ in range(2):
        async with sessions.begin() as session:
            await lock_user(session, user_id)

    async with sessions() as session:
        ids = await session.scalars(select(UserRow.id).where(UserRow.id == user_id))
        assert list(ids) == [user_id]


async def test_lock_user_holds_the_row_lock_until_the_transaction_ends(sessions, user_id):
    async with sessions.begin() as session:
        await lock_user(session, user_id)

    async with sessions.begin() as holder:
        await lock_user(holder, user_id)
        async with sessions() as other:
            locked = select(UserRow.id).where(UserRow.id == user_id).with_for_update(nowait=True)
            with pytest.raises(OperationalError, match="could not obtain lock"):
                await other.execute(locked)

    async with sessions.begin() as other:
        await other.execute(text("SET LOCAL lock_timeout = '1s'"))
        await lock_user(other, user_id)


async def test_lock_existing_user_locks_a_known_user_and_never_creates_one(sessions, user_id):
    async with sessions.begin() as session:
        unknown = await lock_existing_user(session, user_id)
    async with sessions.begin() as session:
        await lock_user(session, user_id)

    async with sessions.begin() as holder:
        known = await lock_existing_user(holder, user_id)
        async with sessions() as other:
            locked = select(UserRow.id).where(UserRow.id == user_id).with_for_update(nowait=True)
            with pytest.raises(OperationalError, match="could not obtain lock"):
                await other.execute(locked)

    assert (unknown, known) == (False, True)
    async with sessions() as session:
        assert await session.get(UserRow, f"{user_id}-other") is None


async def test_lock_existing_user_waits_for_a_write_of_the_user(sessions, database_url, user_id):
    async with sessions.begin() as session:
        await lock_user(session, user_id)
    impatient = create_async_engine(
        database_url, poolclass=NullPool, connect_args={"options": "-c lock_timeout=100"}
    )
    try:
        async with sessions.begin() as holder:
            await lock_user(holder, user_id)
            async with AsyncSession(impatient) as other:
                with pytest.raises(OperationalError, match="lock timeout"):
                    await lock_existing_user(other, user_id)
    finally:
        await impatient.dispose()


async def add_learning_data(sessions, graph, user_id) -> None:
    """A skill entry, a Verification, an archived and an active goal with their steps, a skill
    check with its log, and an adjustment. On the graph of `check_graph_data`, "check-goal" puts
    the first skill's level 2 and the second skill's level 1 in the path of a user who has the
    first at 1.
    """
    skill, other_skill = (skill.id for skill in graph.skills)
    async with sessions() as session:
        await update_skills(session, graph, user_id, [SkillChange(skill, 1)])
    async with sessions.begin() as session:
        await lock_user(session, user_id)
        await record_verification(session, user_id, skill, 1, NOW)
    for _ in range(2):
        async with sessions() as session:
            await set_goal(session, graph, user_id, "check-goal", NOW)
    async with sessions.begin() as session:
        session.add_all(questions(skill, 2, mc=1, eb=1))
    async with sessions() as session:
        await start_skill_check(session, graph, CheckLength(mc=1, eb=1), user_id, skill, 2, NOW)
    async with sessions() as session:
        exclusion = GoalAdjustment(other_skill, "exclusion")
        await set_adjustment(session, graph, user_id, "current", exclusion)


async def row_counts(sessions, user_id) -> dict[str, int]:
    """How many rows of each table belong to the user."""
    goal_ids = select(GoalRow.id).where(GoalRow.user_id == user_id)
    check_ids = select(SkillCheckRow.id).where(SkillCheckRow.user_id == user_id)
    queries = {
        "users": select(func.count()).where(UserRow.id == user_id),
        "skill_entries": select(func.count()).where(SkillEntryRow.user_id == user_id),
        "verifications": select(func.count()).where(VerificationRow.user_id == user_id),
        "goals": select(func.count()).where(GoalRow.user_id == user_id),
        "goal_adjustments": select(func.count()).where(GoalAdjustmentRow.goal_id.in_(goal_ids)),
        "steps": select(func.count()).where(StepRow.goal_id.in_(goal_ids)),
        "skill_checks": select(func.count()).where(SkillCheckRow.user_id == user_id),
        "skill_check_questions": select(func.count()).where(
            SkillCheckQuestionRow.check_id.in_(check_ids)
        ),
    }
    async with sessions() as session:
        return {table: await session.scalar(query) for table, query in queries.items()}


async def test_erase_user_removes_every_row_of_the_user_and_nothing_else(
    sessions, skill_graph, user_id
):
    other = f"{user_id}-other"
    for someone in (user_id, other):
        await add_learning_data(sessions, skill_graph, someone)
    others_before = await row_counts(sessions, other)
    assert all(others_before.values())

    async with sessions() as session:
        await erase_user(session, user_id)

    assert await row_counts(sessions, user_id) == dict.fromkeys(others_before, 0)
    assert await row_counts(sessions, other) == others_before


async def test_erasing_an_unknown_user_creates_nothing(sessions, user_id):
    for _ in range(2):
        async with sessions() as session:
            await erase_user(session, user_id)

    async with sessions() as session:
        assert await session.get(UserRow, user_id) is None


async def test_erase_user_waits_for_the_user_lock(sessions, database_url, skill_graph, user_id):
    await add_learning_data(sessions, skill_graph, user_id)
    before = await row_counts(sessions, user_id)
    impatient = create_async_engine(
        database_url, poolclass=NullPool, connect_args={"options": "-c lock_timeout=100"}
    )
    try:
        async with sessions.begin() as holder:
            await lock_user(holder, user_id)
            async with AsyncSession(impatient) as other:
                with pytest.raises(OperationalError, match="lock timeout"):
                    await erase_user(other, user_id)
    finally:
        await impatient.dispose()

    assert await row_counts(sessions, user_id) == before
