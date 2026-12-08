import functools
from uuid import uuid4

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from go_beyond_your_stack.problems import ProblemError
from go_beyond_your_stack.settings import Settings
from go_beyond_your_stack.skill_checks.answers import Answer
from go_beyond_your_stack.skill_checks.commands import submit_skill_check
from go_beyond_your_stack.skill_checks.models import SkillCheckQuestionRow, SkillCheckRow
from go_beyond_your_stack.skill_checks.queries import read_skill_check
from go_beyond_your_stack.skill_checks.tasks import (
    GRADE_SKILL_CHECK,
    create_queue,
    queue_grading,
)
from go_beyond_your_stack.users.commands import lock_user
from go_beyond_your_stack.users.models import UserRow
from tests.grader_models import all_met
from tests.integration.skill_checks.helpers import (
    EXPLAINED,
    MINUTE,
    NOW,
    answers_to,
    check_log,
    check_row,
    fill_bank,
    new_goal,
    recording_queue,
    start,
    submit,
)

pytestmark = pytest.mark.anyio


async def started(sessions, graph, user_id, skill):
    """A filled bank, a goal, and an open skill check for `skill` 1: 2 MC, then 3 EB."""
    await fill_bank(sessions, skill)
    await new_goal(sessions, graph, user_id)
    return await start(sessions, graph, user_id, skill)


async def test_submit_saves_the_answers_scores_the_mc_ones_and_queues_grading_v9_v15(
    sessions, skill_graph, user_id, skill
):
    check = await started(sessions, skill_graph, user_id, skill)
    mc1, mc2, eb1, eb2, _ = (question.id for question in check.questions)
    answers = [
        Answer(mc1, option=0),
        Answer(mc2, option=3),
        Answer(eb1, text=EXPLAINED),
        Answer(eb2, text=""),
    ]
    queue_grading, queued = recording_queue()

    returned = await submit(sessions, user_id, check, answers, queue_grading)

    assert (returned.status, returned.score, returned.verdict) == ("grading", None, None)
    saved = await check_row(sessions, check.id)
    assert (saved.status, saved.score, saved.verdict) == ("grading", None, None)
    assert (saved.grading_review, saved.pending_fallback) == (False, False)
    log = await check_log(sessions, check.id)
    assert [(row.chosen_option, row.answer_text, row.score) for row in log] == [
        (0, None, 1.0),
        (3, None, 0.0),
        (None, EXPLAINED, None),
        (None, "", None),
        (None, None, None),
    ]
    assert all(row.criteria is None and row.grader_retries is None for row in log)
    assert queued == [check.id]
    async with sessions() as session:
        assert await read_skill_check(session, user_id, check.id) == returned


async def test_a_question_left_out_is_unanswered_and_an_mc_one_scores_0_v12(
    sessions, skill_graph, user_id, skill
):
    check = await started(sessions, skill_graph, user_id, skill)

    returned = await submit(sessions, user_id, check, answers=[])

    assert returned.status == "grading"
    log = await check_log(sessions, check.id)
    assert [(row.chosen_option, row.answer_text, row.score) for row in log] == [
        (None, None, 0.0),
        (None, None, 0.0),
        (None, None, None),
        (None, None, None),
        (None, None, None),
    ]


async def unchanged_and_unqueued(sessions, check, queued) -> bool:
    saved = await check_row(sessions, check.id)
    log = await check_log(sessions, check.id)
    return (
        saved.status == check.status
        and all(row.chosen_option is None and row.answer_text is None for row in log)
        and all(row.score is None for row in log)
        and queued == []
    )


@pytest.mark.parametrize("status", ["grading", "pending", "graded", "abandoned"])
async def test_only_an_open_check_takes_answers_and_a_closed_one_is_left_as_it_is(
    sessions, skill_graph, user_id, skill, status
):
    check = await started(sessions, skill_graph, user_id, skill)
    result = {"score": 1.0, "verdict": "pass"} if status == "graded" else {}
    async with sessions.begin() as session:
        row = await session.get(SkillCheckRow, check.id)
        row.status = status
        for name, value in result.items():
            setattr(row, name, value)
    queue_grading, queued = recording_queue()

    with pytest.raises(ProblemError, match=f"The skill check is {status}") as refused:
        await submit(sessions, user_id, check, queue_grading=queue_grading)

    assert refused.value.code == "skill-check-closed"
    assert (await check_row(sessions, check.id)).status == status
    assert queued == []
    assert all(row.score is None for row in await check_log(sessions, check.id))


async def test_a_check_submitted_twice_keeps_its_first_answers(
    sessions, skill_graph, user_id, skill
):
    check = await started(sessions, skill_graph, user_id, skill)
    queue_grading, queued = recording_queue()
    await submit(sessions, user_id, check, queue_grading=queue_grading)
    before = [(row.chosen_option, row.answer_text) for row in await check_log(sessions, check.id)]

    with pytest.raises(ProblemError) as refused:
        await submit(
            sessions, user_id, check, answers_to(check, option=2, text="Other"), queue_grading
        )

    assert refused.value.code == "skill-check-closed"
    log = await check_log(sessions, check.id)
    assert [(row.chosen_option, row.answer_text) for row in log] == before
    assert queued == [check.id]


async def test_invalid_answers_save_nothing_and_queue_nothing(
    sessions, skill_graph, user_id, skill
):
    check = await started(sessions, skill_graph, user_id, skill)
    mc1, _, eb1, *_ = (question.id for question in check.questions)
    stranger = uuid4()
    answers = [Answer(mc1, option=0), Answer(eb1, option=1), Answer(stranger, text="?")]
    queue_grading, queued = recording_queue()

    with pytest.raises(ProblemError, match="2 problems") as refused:
        await submit(sessions, user_id, check, answers, queue_grading)

    assert refused.value.code == "validation-failed"
    assert refused.value.extensions["errors"] == [
        {
            "detail": "An explain-back question takes a text, not an option",
            "pointer": "/answers/1/option",
        },
        {
            "detail": f"Question {stranger} is not in this skill check",
            "pointer": "/answers/2/question",
        },
    ]
    assert await unchanged_and_unqueued(sessions, check, queued)


async def test_a_question_of_another_check_of_the_user_is_not_in_this_one(
    sessions, skill_graph, user_id, skill, other_skill
):
    check = await started(sessions, skill_graph, user_id, skill)
    await fill_bank(sessions, other_skill)
    other = await start(sessions, skill_graph, user_id, other_skill, at=NOW + MINUTE)
    queue_grading, queued = recording_queue()

    answers = answers_to(other)

    with pytest.raises(ProblemError) as refused:
        await submit(sessions, user_id, check, answers, queue_grading)

    assert refused.value.code == "validation-failed"
    assert refused.value.extensions["errors"] == [
        {
            "detail": f"Question {answer.question} is not in this skill check",
            "pointer": f"/answers/{index}/question",
        }
        for index, answer in enumerate(answers)
    ]
    assert await unchanged_and_unqueued(sessions, check, queued)


async def test_an_unknown_check_or_another_users_is_not_found_and_creates_no_user(
    sessions, skill_graph, user_id, skill
):
    check = await started(sessions, skill_graph, user_id, skill)
    stranger = f"{user_id}-other"
    queue_grading, queued = recording_queue()

    with pytest.raises(ProblemError, match=f"Skill check {check.id} not found") as refused:
        await submit(sessions, stranger, check, queue_grading=queue_grading)

    assert refused.value.code == "not-found"
    assert await unchanged_and_unqueued(sessions, check, queued)
    async with sessions() as session:
        assert await session.get(UserRow, stranger) is None


async def test_submit_waits_for_the_user_lock(sessions, database_url, skill_graph, user_id, skill):
    check = await started(sessions, skill_graph, user_id, skill)
    queue_grading, queued = recording_queue()
    impatient = create_async_engine(
        database_url, poolclass=NullPool, connect_args={"options": "-c lock_timeout=100"}
    )
    try:
        async with sessions.begin() as holder:
            await lock_user(holder, user_id)
            async with AsyncSession(impatient) as other:
                with pytest.raises(OperationalError, match="lock timeout"):
                    await submit_skill_check(
                        other, queue_grading, user_id, check.id, answers_to(check)
                    )
    finally:
        await impatient.dispose()

    assert await unchanged_and_unqueued(sessions, check, queued)


_GRADING_JOBS = text(
    "SELECT count(*) FROM procrastinate_jobs"
    " WHERE task_name = :task AND args->>'check_id' = :check_id"
)


async def test_the_grading_job_commits_or_rolls_back_with_the_submit_av10(
    private_sessions, private_database_url, skill_graph, user_id, skill
):
    # On the real queue: its job is written on the submit's connection. In a database of this
    # test's own, because a worker on the real queue runs every job it finds there.
    sessions = private_sessions
    check = await started(sessions, skill_graph, user_id, skill)
    settings = Settings(database_url=private_database_url)
    queue = create_queue(settings, sessions, skill_graph, model=all_met())
    on_the_queue = functools.partial(queue_grading, queue)
    this_check = {"task": GRADE_SKILL_CHECK, "check_id": str(check.id)}
    engine = create_async_engine(private_database_url, poolclass=NullPool)
    async with queue.open_async():
        # A submit inside a transaction of the test's own, which is then rolled back.
        async with engine.connect() as connection:
            outer = await connection.begin()
            async with AsyncSession(
                connection, join_transaction_mode="create_savepoint"
            ) as session:
                await submit_skill_check(
                    session, on_the_queue, user_id, check.id, answers_to(check)
                )
            uncommitted = await connection.scalar(_GRADING_JOBS, this_check)
            await outer.rollback()
        async with sessions() as session:
            rolled_back = await session.scalar(_GRADING_JOBS, this_check)
        status_after_rollback = (await check_row(sessions, check.id)).status

        await submit(sessions, user_id, check, queue_grading=on_the_queue)
        async with sessions() as session:
            committed = await session.scalar(_GRADING_JOBS, this_check)

        # A worker on that queue then grades the check.
        await queue.run_worker_async(wait=False, install_signal_handlers=False, listen_notify=False)
    await engine.dispose()

    assert (uncommitted, rolled_back, status_after_rollback) == (1, 0, "in_progress")
    assert committed == 1
    graded = await check_row(sessions, check.id)
    assert (graded.status, graded.score, graded.verdict) == ("graded", 1.0, "pass")


async def test_the_database_rejects_an_invalid_answer_or_result(
    sessions, skill_graph, user_id, skill
):
    check = await started(sessions, skill_graph, user_id, skill)
    invalid = [
        (SkillCheckQuestionRow, {"chosen_option": 4}, "ck_skill_check_questions_chosen_option"),
        (
            SkillCheckQuestionRow,
            {"chosen_option": 1, "answer_text": "A"},
            "ck_skill_check_questions_answer",
        ),
        (SkillCheckQuestionRow, {"score": 1.5}, "ck_skill_check_questions_score"),
        (
            SkillCheckRow,
            {"verdict": "maybe", "score": 0.5, "status": "graded"},
            "ck_skill_checks_verdict",
        ),
        (
            SkillCheckRow,
            {"score": 1.1, "verdict": "pass", "status": "graded"},
            "ck_skill_checks_score",
        ),
        (SkillCheckRow, {"status": "graded"}, "ck_skill_checks_result"),
        (SkillCheckRow, {"score": 0.5, "verdict": "fail"}, "ck_skill_checks_result"),
        (SkillCheckRow, {"score": 0.5, "status": "graded"}, "ck_skill_checks_result"),
    ]

    for model, values, constraint in invalid:
        key = SkillCheckRow.id if model is SkillCheckRow else SkillCheckQuestionRow.check_id
        async with sessions() as session:
            with pytest.raises(IntegrityError, match=constraint):
                await session.execute(update(model).where(key == check.id).values(**values))

    async with sessions() as session:
        graded = select(func.count()).where(
            SkillCheckRow.id == check.id, SkillCheckRow.status == "graded"
        )
        assert await session.scalar(graded) == 0
