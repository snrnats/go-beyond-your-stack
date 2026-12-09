from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from go_beyond_your_stack.goals.commands import complete_step, set_adjustment, set_goal
from go_beyond_your_stack.goals.goal_adjustments import GoalAdjustment
from go_beyond_your_stack.problems import ProblemError
from go_beyond_your_stack.skill_checks.commands import start_skill_check
from go_beyond_your_stack.skill_checks.models import (
    QuestionRow,
    SkillCheckQuestionRow,
    SkillCheckRow,
)
from go_beyond_your_stack.skill_checks.queries import read_skill_check
from go_beyond_your_stack.skill_checks.questions import CheckLength
from go_beyond_your_stack.users.commands import lock_user
from go_beyond_your_stack.users.models import UserRow
from tests.integration.skill_checks.helpers import (
    LENGTH,
    MINUTE,
    NOW,
    fill_bank,
    ids,
    new_goal,
    start,
)
from tests.question_bank import multiple_choice

pytestmark = pytest.mark.anyio


async def saved(sessions, user_id) -> list[tuple[UUID, str, list[tuple[UUID, bool]]]]:
    """The user's skill checks, oldest first: id, status, and the log as (question, repeat)."""
    async with sessions() as session:
        checks = await session.scalars(
            select(SkillCheckRow)
            .where(SkillCheckRow.user_id == user_id)
            .order_by(SkillCheckRow.started_at)
        )
        return [(check.id, check.status, await _log(session, check.id)) for check in checks]


async def _log(session, check_id: UUID) -> list[tuple[UUID, bool]]:
    rows = await session.execute(
        select(SkillCheckQuestionRow.question_id, SkillCheckQuestionRow.repeat)
        .where(SkillCheckQuestionRow.check_id == check_id)
        .order_by(SkillCheckQuestionRow.position)
    )
    return [(question_id, repeat) for question_id, repeat in rows]


async def test_start_saves_an_open_check_with_its_log(sessions, skill_graph, user_id, skill):
    bank = await fill_bank(sessions, skill)
    await new_goal(sessions, skill_graph, user_id)

    returned = await start(sessions, skill_graph, user_id, skill)

    assert (returned.skill, returned.level, returned.status, returned.started_at) == (
        skill,
        1,
        "in_progress",
        NOW,
    )
    assert [(q.id, q.kind, q.prompt) for q in returned.questions] == [
        (q.id, q.kind, q.prompt) for q in bank
    ]
    assert await saved(sessions, user_id) == [
        (returned.id, "in_progress", [(q.id, False) for q in bank])
    ]
    async with sessions() as session:
        assert await read_skill_check(session, user_id, returned.id) == returned


async def test_a_second_start_abandons_the_open_check_of_that_increment_v8(
    sessions, skill_graph, user_id, skill
):
    for level in (1, 2):
        await fill_bank(sessions, skill, level)
    await new_goal(sessions, skill_graph, user_id)
    first = await start(sessions, skill_graph, user_id, skill, 1)
    other_increment = await start(sessions, skill_graph, user_id, skill, 2, at=NOW + MINUTE)

    second = await start(sessions, skill_graph, user_id, skill, 1, at=NOW + 2 * MINUTE)

    assert [(check, status) for check, status, _ in await saved(sessions, user_id)] == [
        (first.id, "abandoned"),
        (other_increment.id, "in_progress"),
        (second.id, "in_progress"),
    ]


@pytest.mark.parametrize("status", ["grading", "pending"])
async def test_a_submitted_check_is_never_abandoned_and_stays_beside_the_new_one_v8(
    sessions, skill_graph, user_id, skill, status
):
    await fill_bank(sessions, skill)
    await new_goal(sessions, skill_graph, user_id)
    submitted = await start(sessions, skill_graph, user_id, skill)
    async with sessions.begin() as session:
        await session.execute(
            update(SkillCheckRow).where(SkillCheckRow.id == submitted.id).values(status=status)
        )
    (before,) = await saved(sessions, user_id)

    new = await start(sessions, skill_graph, user_id, skill, at=NOW + MINUTE)

    unchanged, added = await saved(sessions, user_id)
    assert unchanged == before
    assert (unchanged[1], added[:2]) == (status, (new.id, "in_progress"))


async def test_a_user_has_at_most_one_open_check_per_increment_v8(
    sessions, skill_graph, user_id, skill
):
    await fill_bank(sessions, skill)
    await new_goal(sessions, skill_graph, user_id)
    await start(sessions, skill_graph, user_id, skill)

    async with sessions() as session:
        session.add(check_row(user_id, skill))
        with pytest.raises(IntegrityError, match="uq_skill_checks_user_id_skill_id_level_in_pro"):
            await session.commit()


async def test_a_start_the_bank_is_short_for_saves_nothing_and_leaves_the_open_check_open_av14(
    sessions, skill_graph, user_id, skill
):
    await fill_bank(sessions, skill, mc=2, eb=3)
    await new_goal(sessions, skill_graph, user_id)
    await start(sessions, skill_graph, user_id, skill)
    before = await saved(sessions, user_id)

    with pytest.raises(ProblemError, match="holds 2 MC") as refused:
        await start(
            sessions, skill_graph, user_id, skill, at=NOW + MINUTE, length=CheckLength(mc=3, eb=3)
        )

    assert refused.value.code == "no-questions"
    assert await saved(sessions, user_id) == before
    assert [status for _, status, _ in before] == ["in_progress"]


async def test_an_obsolete_increment_refuses_the_start_and_leaves_the_open_check_open_v5(
    sessions, skill_graph, user_id, skill
):
    await fill_bank(sessions, skill)
    await new_goal(sessions, skill_graph, user_id)
    await start(sessions, skill_graph, user_id, skill)
    before = await saved(sessions, user_id)
    async with sessions() as session:
        exclusion = GoalAdjustment(skill, "exclusion")
        await set_adjustment(session, skill_graph, user_id, "current", exclusion)

    with pytest.raises(ProblemError) as refused:
        await start(sessions, skill_graph, user_id, skill, at=NOW + MINUTE)

    assert refused.value.code == "not-in-path"
    assert await saved(sessions, user_id) == before


async def test_a_finished_increment_can_still_be_checked_v5(sessions, skill_graph, user_id, skill):
    await fill_bank(sessions, skill)
    async with sessions() as session:
        goal = await set_goal(session, skill_graph, user_id, "check-goal", NOW)
    step = next(s for s in goal.steps if (s.skill, s.level) == (skill, 1))
    async with sessions() as session:
        await complete_step(session, skill_graph, user_id, "current", step.id, NOW)

    returned = await start(sessions, skill_graph, user_id, skill)

    assert returned.status == "in_progress"


async def test_a_user_with_no_active_goal_cant_start_and_isnt_created_v5(
    sessions, skill_graph, user_id, skill
):
    await fill_bank(sessions, skill)

    with pytest.raises(ProblemError) as refused:
        await start(sessions, skill_graph, user_id, skill)

    assert refused.value.code == "not-in-path"
    async with sessions() as session:
        assert await session.get(UserRow, user_id) is None


async def test_an_unknown_skill_is_rejected_and_saves_nothing(
    sessions, skill_graph, user_id, other_skill
):
    await new_goal(sessions, skill_graph, user_id)

    with pytest.raises(ProblemError, match="1 problem") as refused:
        await start(sessions, skill_graph, user_id, other_skill + 1)

    assert refused.value.code == "validation-failed"
    assert refused.value.extensions["errors"] == [
        {"detail": f"Unknown skill id {other_skill + 1}", "pointer": "/skill"}
    ]
    assert await saved(sessions, user_id) == []


async def test_an_increment_outside_the_path_refuses_the_start_v5(
    sessions, skill_graph, user_id, skill
):
    await fill_bank(sessions, skill, 3)
    await new_goal(sessions, skill_graph, user_id)

    with pytest.raises(ProblemError, match=rf"Increment \({skill}, 3\)") as refused:
        await start(sessions, skill_graph, user_id, skill, 3)

    assert refused.value.code == "not-in-path"
    assert await saved(sessions, user_id) == []


async def test_a_user_who_saw_2_of_6_mc_questions_is_served_unseen_ones_av3(
    sessions, skill_graph, user_id, skill
):
    bank = await fill_bank(sessions, skill, mc=6, eb=3)
    mc, eb = ids(bank[:6]), ids(bank[6:])
    await new_goal(sessions, skill_graph, user_id)
    await start(sessions, skill_graph, user_id, skill)

    await start(sessions, skill_graph, user_id, skill, at=NOW + MINUTE)

    # The first check was abandoned, and what it served still counts as seen (V6).
    first, second = [log for _, _, log in await saved(sessions, user_id)]
    assert first == [(question, False) for question in mc[:2] + eb]
    assert second == [(question, False) for question in mc[2:4]] + [
        (question, True) for question in eb
    ]


async def test_questions_repeat_least_recently_served_first_once_all_were_seen_v6(
    sessions, skill_graph, user_id, skill
):
    q1, q2, q3 = ids(await fill_bank(sessions, skill, mc=3, eb=0))
    await new_goal(sessions, skill_graph, user_id)
    length = CheckLength(mc=2, eb=0)

    for minutes in range(3):
        at = NOW + minutes * MINUTE
        await start(sessions, skill_graph, user_id, skill, at=at, length=length)

    assert [log for _, _, log in await saved(sessions, user_id)] == [
        [(q1, False), (q2, False)],
        [(q3, False), (q1, True)],
        [(q2, True), (q1, True)],
    ]


async def test_what_another_user_was_served_doesnt_count_as_seen_v6(
    sessions, skill_graph, user_id, skill
):
    bank = await fill_bank(sessions, skill, mc=4, eb=6)
    other = f"{user_id}-other"
    for someone in (other, user_id):
        await new_goal(sessions, skill_graph, someone)
    await start(sessions, skill_graph, other, skill)

    await start(sessions, skill_graph, user_id, skill, at=NOW + MINUTE)

    unseen = [(question.id, False) for question in bank[:2] + bank[4:7]]
    assert [log for _, _, log in await saved(sessions, user_id)] == [unseen]
    assert [log for _, _, log in await saved(sessions, other)] == [unseen]


async def test_start_waits_for_the_user_lock(sessions, database_url, skill_graph, user_id, skill):
    await fill_bank(sessions, skill)
    await new_goal(sessions, skill_graph, user_id)
    impatient = create_async_engine(
        database_url, poolclass=NullPool, connect_args={"options": "-c lock_timeout=100"}
    )
    async with sessions.begin() as holder:
        await lock_user(holder, user_id)
        async with AsyncSession(impatient) as other:
            with pytest.raises(OperationalError, match="lock timeout"):
                await start_skill_check(other, skill_graph, LENGTH, user_id, skill, 1, NOW)
    await impatient.dispose()

    assert await saved(sessions, user_id) == []


@pytest.mark.parametrize(
    ("row", "constraint"),
    [
        (lambda user, skill: check_row(user, skill, status="open"), "ck_skill_checks_status"),
        (lambda user, skill: check_row(user, skill, level=5), "ck_skill_checks_level"),
        (lambda _, skill: question_row(skill, kind="essay"), "ck_questions_kind"),
        (lambda _, skill: question_row(skill, level=0), "ck_questions_level"),
    ],
)
async def test_the_database_rejects_an_invalid_row(sessions, user_id, skill, row, constraint):
    async with sessions.begin() as session:
        await lock_user(session, user_id)

    async with sessions() as session:
        session.add(row(user_id, skill))
        with pytest.raises(IntegrityError, match=constraint):
            await session.commit()


async def test_a_check_cant_log_a_question_twice_v6(sessions, skill_graph, user_id, skill):
    question, *_ = await fill_bank(sessions, skill)
    await new_goal(sessions, skill_graph, user_id)
    check = await start(sessions, skill_graph, user_id, skill)

    async with sessions() as session:
        session.add(
            SkillCheckQuestionRow(
                check_id=check.id, position=99, question_id=question.id, repeat=True
            )
        )
        with pytest.raises(IntegrityError, match="uq_skill_check_questions_check_id_question_id"):
            await session.commit()


def check_row(user_id: str, skill: int, **values) -> SkillCheckRow:
    fields = {"id": uuid4(), "user_id": user_id, "skill_id": skill, "level": 1}
    return SkillCheckRow(**{**fields, "status": "in_progress", "started_at": NOW, **values})


def question_row(skill: int, **values) -> QuestionRow:
    fields = {"id": uuid4(), "skill_id": skill, "level": 1, "kind": "mc", "prompt": "Why?"}
    return QuestionRow(**{**fields, "content": multiple_choice(), "created_at": NOW, **values})
