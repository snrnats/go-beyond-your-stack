from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from go_beyond_your_stack.goals.commands import (
    complete_step,
    delete_adjustment,
    recalculate_outdated_goals,
    reopen_step,
    set_adjustment,
    set_goal,
    skip_step,
)
from go_beyond_your_stack.goals.goal_adjustments import GoalAdjustment
from go_beyond_your_stack.goals.models import GoalAdjustmentRow, GoalRow, StepRow
from go_beyond_your_stack.goals.queries import read_goal
from go_beyond_your_stack.goals.schemas import CompletionView, GoalView, StepView
from go_beyond_your_stack.problems import ProblemError
from go_beyond_your_stack.skill_graph.graph import Topic
from go_beyond_your_stack.skills.commands import update_skills
from go_beyond_your_stack.skills.queries import list_skill_entries
from go_beyond_your_stack.skills.skill_entries import SkillChange
from go_beyond_your_stack.users.commands import lock_user
from go_beyond_your_stack.users.models import UserRow

pytestmark = pytest.mark.anyio

# The tiny graph (tests/conftest.py): JavaScript 1, TypeScript 2, Node.js 3. Both 2 and 3 need
# 1 at level 2; 1 -> 2 is a strong transfer. "backend-node" targets 3 at 3 and 2 at 2.
NOW = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
DONE_AT = datetime(2026, 12, 1, 9, 30, tzinfo=UTC)


def summary(goal: GoalView) -> list[tuple[int, int, str | None, str]]:
    return [(s.skill, s.level, s.topic.id if s.topic else None, s.state) for s in goal.steps]


def find(goal: GoalView, skill: int, level: int, topic: str | None = None) -> StepView:
    """The goal's step for a Topic, or the placeholder of an increment."""
    return next(
        s
        for s in goal.steps
        if (s.skill, s.level, s.topic.id if s.topic else None) == (skill, level, topic)
    )


async def new_goal(sessions, graph, user_id) -> GoalView:
    async with sessions() as session:
        return await set_goal(session, graph, user_id, "backend-node", NOW)


async def read(sessions, graph, user_id, goal_ref="current") -> GoalView:
    async with sessions() as session:
        return await read_goal(session, graph, user_id, goal_ref)


async def adjust(sessions, graph, user_id, adjustment, goal_ref="current") -> GoalView:
    async with sessions() as session:
        return await set_adjustment(session, graph, user_id, goal_ref, adjustment)


async def mark(sessions, step_id: UUID, state: str) -> None:
    """Set a step's state directly, without the step rules; a done step gets a user completion."""
    done = state == "done"
    async with sessions.begin() as session:
        await session.execute(
            update(StepRow)
            .where(StepRow.id == step_id)
            .values(
                state=state,
                completion_source="user" if done else None,
                completed_at=DONE_AT if done else None,
                completion_note="Read it" if done else None,
            )
        )


async def test_set_goal_saves_an_active_goal_with_its_gap_and_path(sessions, skill_graph, user_id):
    returned = await new_goal(sessions, skill_graph, user_id)

    assert (returned.status, returned.revision, returned.graph_version) == ("active", 1, "tiny-1")
    assert [(i.skill, i.required_level, i.origin, i.required_by) for i in returned.gap.items] == [
        (1, 2, "prerequisite", [2, 3]),
        (2, 2, "target", []),
        (3, 3, "target", []),
    ]
    # JavaScript first; then Node.js 1 unblocks the most (L5 a), then TypeScript by skill id.
    assert summary(returned) == [
        (1, 1, None, "todo"),
        (1, 2, None, "todo"),
        (3, 1, None, "todo"),
        (2, 1, "ts-why", "todo"),
        (2, 1, "ts-types", "todo"),
        (3, 2, None, "todo"),
        (2, 2, None, "todo"),
        (3, 3, None, "todo"),
    ]
    assert await read(sessions, skill_graph, user_id) == returned
    async with sessions() as session:
        assert (await session.get_one(GoalRow, returned.id)).created_at == NOW


async def test_set_goal_archives_the_active_goal_and_leaves_it_untouched(
    sessions, skill_graph, user_id
):
    old = await new_goal(sessions, skill_graph, user_id)
    await adjust(sessions, skill_graph, user_id, GoalAdjustment(3, "exclusion"))
    before = await read(sessions, skill_graph, user_id)

    new = await new_goal(sessions, skill_graph, user_id)

    archived = await read(sessions, skill_graph, user_id, old.id)
    assert archived == before.model_copy(update={"status": "archived"})
    assert new.id != old.id
    assert await read(sessions, skill_graph, user_id) == new
    assert new.gap.adjustments == []


async def test_a_user_has_at_most_one_active_goal(sessions, skill_graph, user_id):
    await new_goal(sessions, skill_graph, user_id)

    async with sessions() as session:
        session.add(
            GoalRow(
                id=uuid4(),
                user_id=user_id,
                template_id="backend-node",
                status="active",
                revision=1,
                graph_version="tiny-1",
                gap={},
                created_at=NOW,
            )
        )
        with pytest.raises(IntegrityError, match="uq_goals_user_id_active"):
            await session.commit()


async def test_an_unknown_template_saves_nothing(sessions, skill_graph, user_id):
    async with sessions() as session:
        with pytest.raises(ProblemError) as raised:
            await set_goal(session, skill_graph, user_id, "astronaut", NOW)

    assert raised.value.code == "validation-failed"
    async with sessions() as session:
        assert await session.get(UserRow, user_id) is None


async def test_an_exclusion_makes_the_items_steps_obsolete_in_a_new_revision(
    sessions, skill_graph, user_id
):
    await new_goal(sessions, skill_graph, user_id)

    returned = await adjust(sessions, skill_graph, user_id, GoalAdjustment(3, "exclusion"))

    assert returned.revision == 2
    assert [a.model_dump() for a in returned.gap.adjustments] == [
        {"skill": 3, "kind": "exclusion", "level": None}
    ]
    assert [i.skill for i in returned.gap.items] == [1, 2]
    assert [state for *_, state in summary(returned)][-3:] == ["obsolete"] * 3
    assert await read(sessions, skill_graph, user_id) == returned


async def test_an_adjustment_replaces_the_one_the_skill_has(sessions, skill_graph, user_id):
    goal = await new_goal(sessions, skill_graph, user_id)
    await adjust(sessions, skill_graph, user_id, GoalAdjustment(3, "exclusion"))

    returned = await adjust(
        sessions, skill_graph, user_id, GoalAdjustment(3, "addition", 4), goal.id
    )

    assert [(a.skill, a.kind, a.level) for a in returned.gap.adjustments] == [(3, "addition", 4)]
    assert returned.gap.items[-1].required_level == 4
    async with sessions() as session:
        count = await session.scalar(
            select(func.count())
            .select_from(GoalAdjustmentRow)
            .where(GoalAdjustmentRow.goal_id == goal.id)
        )
    assert count == 1


async def test_delete_adjustment_restores_the_item(sessions, skill_graph, user_id):
    await new_goal(sessions, skill_graph, user_id)
    excluded = await adjust(sessions, skill_graph, user_id, GoalAdjustment(3, "exclusion"))

    async with sessions() as session:
        returned = await delete_adjustment(session, skill_graph, user_id, "current", 3)

    assert returned.revision == 3
    assert returned.gap.adjustments == []
    assert [i.skill for i in returned.gap.items] == [1, 2, 3]
    # The obsolete steps stay; Node.js gets new ones (C10).
    obsolete = [s.id for s in excluded.steps if s.state == "obsolete"]
    assert [s.id for s in returned.steps if s.state == "obsolete"] == obsolete
    old_ids = {s.id for s in excluded.steps}
    assert [(s.skill, s.state) for s in returned.steps if s.id not in old_ids] == [(3, "todo")] * 3


@pytest.mark.parametrize(
    "write",
    [
        pytest.param(
            lambda s, g, u, ref: set_adjustment(s, g, u, ref, GoalAdjustment(1, "exclusion")),
            id="set",
        ),
        pytest.param(lambda s, g, u, ref: delete_adjustment(s, g, u, ref, 3), id="delete"),
    ],
)
async def test_an_archived_goal_refuses_writes_and_nothing_changes(
    sessions, skill_graph, user_id, write
):
    old = await new_goal(sessions, skill_graph, user_id)
    await adjust(sessions, skill_graph, user_id, GoalAdjustment(3, "exclusion"))
    await new_goal(sessions, skill_graph, user_id)
    before = await read(sessions, skill_graph, user_id, old.id)

    async with sessions() as session:
        with pytest.raises(ProblemError) as raised:
            await write(session, skill_graph, user_id, old.id)

    assert raised.value.code == "goal-archived"
    assert await read(sessions, skill_graph, user_id, old.id) == before


@pytest.mark.parametrize(
    ("goal_ref", "code"), [("current", "no-active-goal"), (uuid4(), "not-found")]
)
async def test_a_missing_goal_refuses_writes_and_creates_no_user(
    sessions, skill_graph, user_id, goal_ref, code
):
    async with sessions() as session:
        with pytest.raises(ProblemError) as raised:
            await set_adjustment(
                session, skill_graph, user_id, goal_ref, GoalAdjustment(1, "exclusion")
            )

    assert raised.value.code == code
    async with sessions() as session:
        assert await session.get(UserRow, user_id) is None


async def test_deleting_a_missing_adjustment_changes_nothing(sessions, skill_graph, user_id):
    goal = await new_goal(sessions, skill_graph, user_id)

    async with sessions() as session:
        with pytest.raises(ProblemError) as raised:
            await delete_adjustment(session, skill_graph, user_id, "current", 3)

    assert raised.value.code == "not-found"
    assert await read(sessions, skill_graph, user_id) == goal


async def test_a_skill_change_recalculates_and_keeps_finished_steps_and_ids(
    sessions, skill_graph, user_id
):
    goal = await new_goal(sessions, skill_graph, user_id)
    js_1, js_2, ts_why, ts_types = (
        find(goal, 1, 1),
        find(goal, 1, 2),
        find(goal, 2, 1, "ts-why"),
        find(goal, 2, 1, "ts-types"),
    )
    await mark(sessions, js_1.id, "done")
    await mark(sessions, ts_why.id, "skipped")

    # JavaScript 3: no JavaScript increments are needed, and TypeScript is assumed at 2.
    async with sessions() as session:
        await update_skills(session, skill_graph, user_id, [SkillChange(1, 3)])

    returned = await read(sessions, skill_graph, user_id)
    assert returned.revision == 2
    states = {s.id: s.state for s in returned.steps}
    assert (states[js_1.id], states[ts_why.id]) == ("done", "skipped")
    assert returned.steps[0].completion == CompletionView(source="user", at=DONE_AT, note="Read it")
    # Finished work keeps its place in the order: JavaScript 1 still comes before Node.js.
    assert summary(returned)[:5] == [
        (1, 1, None, "done"),
        (3, 1, None, "todo"),
        (3, 2, None, "todo"),
        (3, 3, None, "todo"),
        (2, 1, "ts-why", "skipped"),
    ]
    assert [s.id for s in returned.steps if s.state == "obsolete"] == [
        js_2.id,
        ts_types.id,
        find(goal, 2, 2).id,
    ]
    node_steps = [s.id for s in returned.steps if s.skill == 3]
    assert node_steps == [s.id for s in goal.steps if s.skill == 3]


async def test_a_skill_change_with_no_goal_recalculates_nothing(sessions, skill_graph, user_id):
    async with sessions() as session:
        await update_skills(session, skill_graph, user_id, [SkillChange(1, 3)])

    async with sessions() as session:
        assert await session.scalar(select(GoalRow).where(GoalRow.user_id == user_id)) is None


async def test_a_new_goal_starts_topics_done_under_an_archived_goal_as_done(
    sessions, skill_graph, user_id
):
    # C12
    old = await new_goal(sessions, skill_graph, user_id)
    ts_why = find(old, 2, 1, "ts-why")
    await complete(sessions, skill_graph, user_id, ts_why.id, note="Read it")

    new = await new_goal(sessions, skill_graph, user_id)

    copied = find(new, 2, 1, "ts-why")
    assert (copied.topic and copied.topic.id, copied.state) == ("ts-why", "done")
    assert copied.id != ts_why.id
    assert copied.completion == CompletionView(source="user", at=NOW, note="Read it")
    assert [s.state for s in new.steps].count("done") == 1


# C9 recalculation reaches every user, so these tests run on a database of their own.
TINY_2_TOPIC = Topic("node-intro", 3, 1, 1, "Node.js intro", 20)


def tiny_2(skill_graph):
    return replace(skill_graph, version="tiny-2", topics=(*skill_graph.topics, TINY_2_TOPIC))


async def test_outdated_goals_are_recalculated_for_a_new_graph_version(
    private_sessions, skill_graph, user_id
):
    sessions = private_sessions
    goal = await new_goal(sessions, skill_graph, user_id)
    new_graph = tiny_2(skill_graph)

    assert await recalculate_outdated_goals(sessions, new_graph) == 1

    returned = await read(sessions, new_graph, user_id)
    assert (returned.revision, returned.graph_version) == (2, "tiny-2")
    node_1 = [(s.topic.id if s.topic else None, s.state) for s in returned.steps if s.skill == 3]
    assert ("node-intro", "todo") in node_1
    assert (None, "obsolete") in node_1
    placeholder = find(goal, 3, 1).id
    new_step = find(returned, 3, 1, "node-intro")
    kept = [s.id for s in returned.steps if s.state == "todo" and s.id != new_step.id]
    assert kept == [s.id for s in goal.steps if s.id != placeholder]


async def test_a_goal_already_recalculated_gets_no_extra_revision(
    private_sessions, skill_graph, user_id
):
    await new_goal(private_sessions, skill_graph, user_id)
    await recalculate_outdated_goals(private_sessions, tiny_2(skill_graph))

    assert await recalculate_outdated_goals(private_sessions, tiny_2(skill_graph)) == 0

    assert (await read(private_sessions, skill_graph, user_id)).revision == 2


async def test_up_to_date_and_archived_goals_are_not_recalculated(
    private_sessions, skill_graph, user_id
):
    sessions = private_sessions
    old = await new_goal(sessions, skill_graph, user_id)
    await new_goal(sessions, skill_graph, user_id)
    async with sessions.begin() as session:
        await session.execute(
            update(GoalRow).where(GoalRow.id == old.id).values(graph_version="tiny-0")
        )

    assert await recalculate_outdated_goals(sessions, skill_graph) == 0

    assert (await read(sessions, skill_graph, user_id)).revision == 1
    assert (await read(sessions, skill_graph, user_id, old.id)).revision == 1


async def test_a_failing_user_is_logged_and_the_others_are_recalculated(
    private_sessions, private_database_url, skill_graph, caplog
):
    stuck, other = f"stuck-{uuid4().hex}", f"other-{uuid4().hex}"
    for user in (stuck, other):
        await new_goal(private_sessions, skill_graph, user)
    impatient = create_async_engine(
        private_database_url, poolclass=NullPool, connect_args={"options": "-c lock_timeout=100"}
    )

    async with private_sessions.begin() as holder:
        await lock_user(holder, stuck)
        recalculated = await recalculate_outdated_goals(
            async_sessionmaker(impatient, expire_on_commit=False), tiny_2(skill_graph)
        )
    await impatient.dispose()

    assert recalculated == 1
    assert f"Recalculating the active goal of user {stuck} failed" in caplog.text
    assert (await read(private_sessions, skill_graph, stuck)).revision == 1
    assert (await read(private_sessions, skill_graph, other)).revision == 2


async def test_set_goal_waits_for_the_user_lock(sessions, database_url, skill_graph, user_id):
    impatient = create_async_engine(
        database_url, poolclass=NullPool, connect_args={"options": "-c lock_timeout=100"}
    )
    async with sessions.begin() as holder:
        await lock_user(holder, user_id)
        async with AsyncSession(impatient) as other:
            with pytest.raises(OperationalError, match="lock timeout"):
                await set_goal(other, skill_graph, user_id, "backend-node", NOW)
    await impatient.dispose()

    async with sessions() as session:
        assert await session.scalar(select(GoalRow).where(GoalRow.user_id == user_id)) is None


async def test_goals_are_deleted_with_their_user(sessions, skill_graph, user_id):
    goal = await new_goal(sessions, skill_graph, user_id)
    await adjust(sessions, skill_graph, user_id, GoalAdjustment(3, "exclusion"))

    async with sessions.begin() as session:
        await session.delete(await session.get_one(UserRow, user_id))

    async with sessions() as session:
        for table, column in [
            (GoalRow, GoalRow.id),
            (GoalAdjustmentRow, GoalAdjustmentRow.goal_id),
            (StepRow, StepRow.goal_id),
        ]:
            assert (
                await session.scalar(
                    select(func.count()).select_from(table).where(column == goal.id)
                )
                == 0
            )


@pytest.mark.parametrize(
    ("row", "constraint"),
    [
        (lambda g: GoalAdjustmentRow(goal_id=g, skill_id=1, kind="addition"), "kind_level"),
        (
            lambda g: GoalAdjustmentRow(goal_id=g, skill_id=1, kind="exclusion", level=2),
            "kind_level",
        ),
        (
            lambda g: GoalAdjustmentRow(goal_id=g, skill_id=1, kind="addition", level=5),
            "kind_level",
        ),
        (lambda g: GoalAdjustmentRow(goal_id=g, skill_id=1, kind="removal"), "kind_level"),
        (lambda g: step_row(g, state="done"), "ck_steps_completion"),
        (lambda g: step_row(g, completion_source="user", completed_at=NOW), "ck_steps_completion"),
        (lambda g: step_row(g, completion_note="x"), "ck_steps_completion_fields"),
        (lambda g: step_row(g, state="started"), "ck_steps_state"),
        (lambda g: step_row(g, level=0), "ck_steps_level"),
    ],
)
async def test_the_database_rejects_an_invalid_row(sessions, skill_graph, user_id, row, constraint):
    goal = await new_goal(sessions, skill_graph, user_id)

    async with sessions() as session:
        session.add(row(goal.id))
        with pytest.raises(IntegrityError, match=constraint):
            await session.commit()


def step_row(goal_id: UUID, **values) -> StepRow:
    fields = {"id": uuid4(), "goal_id": goal_id, "position": 99, "skill_id": 1, "level": 1}
    return StepRow(**{**fields, "state": "todo", **values})


# Progress (§5): complete, skip and reopen a step.


async def entries(sessions, user_id) -> list[tuple[int, int, int, str]]:
    async with sessions() as session:
        views = await list_skill_entries(session, user_id)
    return [(e.skill, e.level, e.years, e.source) for e in views]


async def complete(sessions, graph, user_id, step_id, note=None) -> GoalView:
    async with sessions() as session:
        return await complete_step(session, graph, user_id, "current", step_id, NOW, note)


async def reopen(sessions, graph, user_id, step_id) -> GoalView:
    async with sessions() as session:
        return await reopen_step(session, graph, user_id, "current", step_id, NOW)


def five_ts_topics(skill_graph):
    """The tiny graph with 5 Topics for TypeScript 1, so one of its steps can be skipped (C2)."""
    extra = tuple(Topic(f"ts-extra-{n}", 2, 1, 2 + n, f"Extra {n}", 15) for n in (1, 2, 3))
    return replace(skill_graph, topics=(*skill_graph.topics, *extra))


async def test_complete_and_reopen_persist_the_step_and_its_completion(
    sessions, skill_graph, user_id
):
    goal = await new_goal(sessions, skill_graph, user_id)
    ts_why = find(goal, 2, 1, "ts-why")

    completed = await complete(sessions, skill_graph, user_id, ts_why.id, note="Read it")

    assert find(completed, 2, 1, "ts-why").completion == CompletionView(
        source="user", at=NOW, note="Read it"
    )
    assert completed.revision == 1
    assert await read(sessions, skill_graph, user_id) == completed
    reopened = await reopen(sessions, skill_graph, user_id, ts_why.id)
    assert reopened == await read(sessions, skill_graph, user_id) == goal


async def test_skip_persists_the_step(sessions, skill_graph, user_id):
    graph = five_ts_topics(skill_graph)
    goal = await new_goal(sessions, graph, user_id)

    async with sessions() as session:
        returned = await skip_step(
            session, graph, user_id, goal.id, find(goal, 2, 1, "ts-why").id, NOW
        )

    assert find(returned, 2, 1, "ts-why").state == "skipped"
    assert await read(sessions, graph, user_id) == returned


async def test_finishing_an_increment_raises_the_skill_entry_without_recalculating_c4(
    sessions, skill_graph, user_id
):
    goal = await new_goal(sessions, skill_graph, user_id)

    returned = await complete(sessions, skill_graph, user_id, find(goal, 1, 1).id)

    assert await entries(sessions, user_id) == [(1, 1, 0, "path")]
    # JavaScript 1 needs no other change to the gap (C5): same revision and steps, but the gap
    # is refreshed.
    assert returned.revision == 1
    assert summary(returned) == [(1, 1, None, "done"), *summary(goal)[1:]]
    assert [(i.skill, i.stated_level) for i in returned.gap.items] == [(1, 1), (2, 0), (3, 0)]
    assert await read(sessions, skill_graph, user_id) == returned


async def test_a_raise_that_starts_a_transfer_recalculates_the_path_c5(
    sessions, skill_graph, user_id
):
    async with sessions() as session:
        await update_skills(session, skill_graph, user_id, [SkillChange(1, 1, 4)])
    goal = await new_goal(sessions, skill_graph, user_id)

    returned = await complete(sessions, skill_graph, user_id, find(goal, 1, 2).id)

    # JavaScript 2 makes TypeScript 2 assumed: its steps become obsolete in a new revision.
    assert await entries(sessions, user_id) == [(1, 2, 4, "path")]
    assert returned.revision == 2
    assert [i.skill for i in returned.gap.items] == [3]
    assert {s.state for s in returned.steps if s.skill == 2} == {"obsolete"}
    assert await read(sessions, skill_graph, user_id) == returned


async def test_reopening_never_lowers_the_entry_or_recalculates_c3(sessions, skill_graph, user_id):
    goal = await new_goal(sessions, skill_graph, user_id)
    for skill, level in [(1, 1), (1, 2)]:
        raised = await complete(sessions, skill_graph, user_id, find(goal, skill, level).id)

    returned = await reopen(sessions, skill_graph, user_id, find(goal, 1, 2).id)

    assert await entries(sessions, user_id) == [(1, 2, 0, "path")]
    assert returned.revision == raised.revision == 2
    assert returned.gap == raised.gap
    assert find(returned, 1, 2).state == "todo"
    assert await read(sessions, skill_graph, user_id) == returned


async def assert_refused_and_unchanged(sessions, graph, user_id, change, code) -> None:
    """`change(session)` raises the problem `code`, and the goal and profile stay as they were."""
    before = await read(sessions, graph, user_id)
    entries_before = await entries(sessions, user_id)

    async with sessions() as session:
        with pytest.raises(ProblemError) as raised:
            await change(session)

    assert raised.value.code == code
    assert await read(sessions, graph, user_id) == before
    assert await entries(sessions, user_id) == entries_before


async def test_completing_a_done_step_is_refused_and_saves_nothing(sessions, skill_graph, user_id):
    goal = await new_goal(sessions, skill_graph, user_id)
    ts_why = find(goal, 2, 1, "ts-why").id
    await complete(sessions, skill_graph, user_id, ts_why)

    await assert_refused_and_unchanged(
        sessions,
        skill_graph,
        user_id,
        lambda session: complete_step(session, skill_graph, user_id, "current", ts_why, NOW),
        "invalid-step-transition",
    )


async def test_a_skip_over_the_limit_is_refused_and_saves_nothing(sessions, skill_graph, user_id):
    goal = await new_goal(sessions, skill_graph, user_id)
    js_1 = find(goal, 1, 1).id

    await assert_refused_and_unchanged(
        sessions,
        skill_graph,
        user_id,
        lambda session: skip_step(session, skill_graph, user_id, "current", js_1, NOW),
        "skip-limit",
    )


async def test_an_obsolete_step_is_refused_and_saves_nothing(sessions, skill_graph, user_id):
    goal = await new_goal(sessions, skill_graph, user_id)
    await adjust(sessions, skill_graph, user_id, GoalAdjustment(3, "exclusion"))
    node_1 = find(goal, 3, 1).id

    await assert_refused_and_unchanged(
        sessions,
        skill_graph,
        user_id,
        lambda session: reopen_step(session, skill_graph, user_id, "current", node_1, NOW),
        "step-obsolete",
    )


async def test_a_step_of_another_goal_is_not_found(sessions, skill_graph, user_id):
    old = await new_goal(sessions, skill_graph, user_id)
    await new_goal(sessions, skill_graph, user_id)

    with pytest.raises(ProblemError) as raised:
        await complete(sessions, skill_graph, user_id, find(old, 1, 1).id)

    assert raised.value.code == "not-found"


async def test_an_archived_goal_refuses_step_changes(sessions, skill_graph, user_id):
    old = await new_goal(sessions, skill_graph, user_id)
    await new_goal(sessions, skill_graph, user_id)

    async with sessions() as session:
        with pytest.raises(ProblemError) as raised:
            await complete_step(session, skill_graph, user_id, old.id, find(old, 1, 1).id, NOW)

    assert raised.value.code == "goal-archived"
    assert await read(sessions, skill_graph, user_id, old.id) == old.model_copy(
        update={"status": "archived"}
    )


async def remove_skill(sessions, graph, user_id, skill: int) -> None:
    async with sessions() as session:
        await update_skills(session, graph, user_id, [SkillChange(skill, 0)])


async def test_a_new_goal_raises_the_entry_of_an_increment_that_starts_done_c12_c4(
    sessions, skill_graph, user_id
):
    old = await new_goal(sessions, skill_graph, user_id)
    for topic_id in ("ts-why", "ts-types"):
        await complete(sessions, skill_graph, user_id, find(old, 2, 1, topic_id).id)
    await remove_skill(sessions, skill_graph, user_id, 2)

    new = await new_goal(sessions, skill_graph, user_id)

    # TypeScript 1 counts through the profile, so the new path starts at TypeScript 2.
    assert await entries(sessions, user_id) == [(2, 1, 0, "path")]
    assert new.revision == 1
    assert [s.level for s in new.steps if s.skill == 2] == [2]
    assert next(i for i in new.gap.items if i.skill == 2).stated_level == 1
    assert await read(sessions, skill_graph, user_id) == new


async def test_a_new_goal_is_built_to_a_fixed_point_c12_c4_c5(sessions, skill_graph, user_id):
    graph = replace(skill_graph, topics=(*skill_graph.topics, Topic("js-2", 1, 2, 1, "JS", 20)))
    old = await new_goal(sessions, graph, user_id)
    await complete(sessions, graph, user_id, find(old, 1, 2, "js-2").id)
    await remove_skill(sessions, graph, user_id, 1)

    new = await new_goal(sessions, graph, user_id)

    # js-2 starts done, so JavaScript is raised to 2, TypeScript is assumed at 2, and only
    # Node.js is left: revision 1, nothing obsolete.
    assert await entries(sessions, user_id) == [(1, 2, 0, "path")]
    assert new.revision == 1
    assert [i.skill for i in new.gap.items] == [3]
    assert summary(new) == [(3, 1, None, "todo"), (3, 2, None, "todo"), (3, 3, None, "todo")]


async def test_completing_again_after_an_exclusion_doesnt_finish_the_increment_c4(
    sessions, skill_graph, user_id
):
    goal = await new_goal(sessions, skill_graph, user_id)
    ts_why = find(goal, 2, 1, "ts-why").id
    await complete(sessions, skill_graph, user_id, ts_why)
    # Excluding TypeScript makes ts-types obsolete; ts-why stays done.
    await adjust(sessions, skill_graph, user_id, GoalAdjustment(2, "exclusion"))
    await reopen(sessions, skill_graph, user_id, ts_why)

    returned = await complete(sessions, skill_graph, user_id, ts_why)

    # ts-types has no done or skipped step, so TypeScript 1 isn't finished.
    assert await entries(sessions, user_id) == []
    assert find(returned, 2, 1, "ts-types").state == "obsolete"


async def test_two_skips_in_one_increment_serialize_on_the_user_lock_c2(
    sessions, database_url, skill_graph, user_id
):
    graph = five_ts_topics(skill_graph)
    goal = await new_goal(sessions, graph, user_id)
    first, second = find(goal, 2, 1, "ts-why").id, find(goal, 2, 1, "ts-types").id
    impatient = create_async_engine(
        database_url, poolclass=NullPool, connect_args={"options": "-c lock_timeout=100"}
    )

    # While the first skip's transaction holds the user lock, the second one waits.
    async with sessions.begin() as first_skip:
        await lock_user(first_skip, user_id)
        async with AsyncSession(impatient) as other:
            with pytest.raises(OperationalError, match="lock timeout"):
                await skip_step(other, graph, user_id, "current", second, NOW)
        await first_skip.execute(update(StepRow).where(StepRow.id == first).values(state="skipped"))
    await impatient.dispose()

    # Once it has committed, the second skip sees it and is refused.
    async with sessions() as session:
        with pytest.raises(ProblemError) as raised:
            await skip_step(session, graph, user_id, "current", second, NOW)

    assert raised.value.code == "skip-limit"
    returned = await read(sessions, graph, user_id)
    assert [s.topic.id for s in returned.steps if s.state == "skipped" and s.topic] == ["ts-why"]
