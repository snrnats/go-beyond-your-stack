import logging
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from go_beyond_your_stack.goals.commands import complete_step, set_adjustment, skip_step
from go_beyond_your_stack.goals.goal_adjustments import GoalAdjustment
from go_beyond_your_stack.goals.models import GoalRow
from go_beyond_your_stack.goals.queries import read_goal, read_next
from go_beyond_your_stack.skill_checks.commands import grade_skill_check
from go_beyond_your_stack.skill_checks.grading import ExplainBackGrading
from go_beyond_your_stack.skill_checks.queries import list_skill_checks, read_skill_check
from go_beyond_your_stack.skill_checks.questions import Rubric
from go_beyond_your_stack.skill_graph.loader import parse_skill_graph
from go_beyond_your_stack.skills.models import SkillEntryRow, VerificationRow
from go_beyond_your_stack.users.commands import erase_user, lock_user
from go_beyond_your_stack.users.models import UserRow
from tests.integration.skill_checks.helpers import (
    EXPLAINED,
    MINUTE,
    NOT_IN_THE_ANSWER,
    NOW,
    PROVIDER_DOWN,
    SCORING,
    answers_to,
    check_gone,
    check_log,
    check_row,
    fake_grader,
    fill_bank,
    grade,
    new_goal,
    start,
    submit,
)

pytestmark = pytest.mark.anyio

GRADED_AT = NOW + 5 * MINUTE
COMMANDS_LOGGER = "go_beyond_your_stack.skill_checks.commands"
K123 = ["K1", "K2", "K3"]


async def submitted(sessions, graph, user_id, skill, **answers):
    """A goal and a submitted skill check for `skill` 1 (2 MC, 3 EB), every answer right unless
    `answers` say otherwise (see `answers_to`)."""
    await fill_bank(sessions, skill)
    await new_goal(sessions, graph, user_id)
    check = await start(sessions, graph, user_id, skill)
    return await submit(sessions, user_id, check, answers_to(check, **answers))


def with_topics(graph_data: dict, count: int):
    """The graph with `count` Topics for level 1 of its first skill, so that increment has as
    many steps: "t1", "t2", …"""
    skill = graph_data["nodes"][0]["id"]
    topics = [
        {
            "id": f"t{n}",
            "skill": skill,
            "level": 1,
            "order": n,
            "title": f"Topic {n}",
            "minutes": 20,
        }
        for n in range(1, count + 1)
    ]
    return parse_skill_graph({**graph_data, "topics": topics})


async def goal(sessions, graph, user_id):
    async with sessions() as session:
        return await read_goal(session, graph, user_id, "current")


def steps_of(goal_view, skill: int, level: int = 1) -> list[tuple[str | None, str, str | None]]:
    """The steps of an increment as (topic id, state, completion source)."""
    return [
        (s.topic.id if s.topic else None, s.state, s.completion.source if s.completion else None)
        for s in goal_view.steps
        if (s.skill, s.level) == (skill, level)
    ]


async def entries(sessions, user_id) -> list[tuple[int, int, str]]:
    async with sessions() as session:
        rows = await session.scalars(select(SkillEntryRow).where(SkillEntryRow.user_id == user_id))
        return [(row.skill_id, row.level, row.source) for row in rows]


async def verifications(sessions, user_id) -> list[tuple[int, int, object]]:
    async with sessions() as session:
        rows = await session.scalars(
            select(VerificationRow).where(VerificationRow.user_id == user_id)
        )
        return [(row.skill_id, row.level, row.verified_at) for row in rows]


async def test_the_job_grades_the_answers_and_finishes_the_check_v10_v13_v14(
    sessions, skill_graph, user_id, skill
):
    check = await submitted(sessions, skill_graph, user_id, skill)
    grader, asked = fake_grader("met")

    status = await grade(sessions, skill_graph, check.id, grader)

    assert status == "graded"
    assert asked == [EXPLAINED] * 3
    saved = await check_row(sessions, check.id)
    assert (saved.status, saved.score, saved.verdict) == ("graded", 1.0, "pass")
    assert (saved.grading_review, saved.pending_fallback) == (False, False)
    log = await check_log(sessions, check.id)
    assert [row.score for row in log] == [1.0] * 5
    assert [(row.overridden_criteria, row.grader_retries) for row in log[2:]] == [([], 0)] * 3
    assert log[2].criteria == [
        {"id": criterion, "result": "met", "evidence": EXPLAINED, "reason": None}
        for criterion in K123
    ]
    assert [row.criteria for row in log[:2]] == [None, None]


async def test_the_graded_check_reads_back_with_criteria_score_and_verdict_v15(
    sessions, skill_graph, user_id, skill
):
    check = await submitted(sessions, skill_graph, user_id, skill, option=1)
    grader, _ = fake_grader("not_met")

    await grade(sessions, skill_graph, check.id, grader)

    async with sessions() as session:
        view = await read_skill_check(session, user_id, check.id)
        history = await list_skill_checks(session, user_id, None, None, limit=10)
    assert (view.status, view.score, view.verdict) == ("graded", 0.0, "fail")
    mc, eb = (view.questions[index].model_dump()["result"] for index in (0, 2))
    assert mc == {"chosen": 1, "correct": 0, "misconception": "Misconception 1"}
    assert eb["answer"] == EXPLAINED
    assert eb["criteria"] == [
        {
            "id": f"K{number}",
            "text": f"Criterion {number}",
            "points": points,
            "result": "not_met",
            "evidence": None,
            "reason": "Your answer misses it.",
        }
        for number, points in ((1, 2), (2, 1), (3, 1))
    ]
    assert [(item.id, item.score, item.verdict) for item in history.items] == [
        (check.id, 0.0, "fail")
    ]


async def test_a_pass_marks_the_todo_steps_done_raises_the_entry_and_verifies_av8(
    sessions, graph_data, user_id, skill
):
    graph = with_topics(graph_data, 3)
    check = await submitted(sessions, graph, user_id, skill)
    before = await goal(sessions, graph, user_id)
    async with sessions() as session:
        await complete_step(session, graph, user_id, "current", before.steps[0].id, NOW)
    grader, _ = fake_grader("met")

    status = await grade(sessions, graph, check.id, grader, at=GRADED_AT)

    assert status == "graded"
    after = await goal(sessions, graph, user_id)
    assert steps_of(after, skill) == [
        ("t1", "done", "user"),
        ("t2", "done", "check"),
        ("t3", "done", "check"),
    ]
    assert [s.completion.at for s in after.steps[:3]] == [NOW, GRADED_AT, GRADED_AT]
    assert [s.completion.note for s in after.steps[:3]] == [None, None, None]
    assert await entries(sessions, user_id) == [(skill, 1, "path")]
    assert next(item.stated_level for item in after.gap.items if item.skill == skill) == 1
    assert await verifications(sessions, user_id) == [(skill, 1, GRADED_AT)]
    # The Verification shows on the increment's steps, and `next` moves on (C7).
    assert [s.verified for s in after.steps] == [True, True, True, False, False]
    async with sessions() as session:
        upcoming = await read_next(session, graph, user_id, "current", GRADED_AT)
    assert [(s.skill, s.level) for s in upcoming.steps] == [(skill, 2)]


async def test_a_pass_leaves_skipped_steps_skipped_and_they_still_finish_the_increment_v16(
    sessions, graph_data, user_id, skill
):
    graph = with_topics(graph_data, 5)
    check = await submitted(sessions, graph, user_id, skill)
    before = await goal(sessions, graph, user_id)
    async with sessions() as session:
        await skip_step(session, graph, user_id, "current", before.steps[1].id, NOW)
    grader, _ = fake_grader("met")

    await grade(sessions, graph, check.id, grader)

    after = await goal(sessions, graph, user_id)
    assert steps_of(after, skill) == [
        ("t1", "done", "check"),
        ("t2", "skipped", None),
        ("t3", "done", "check"),
        ("t4", "done", "check"),
        ("t5", "done", "check"),
    ]
    assert await entries(sessions, user_id) == [(skill, 1, "path")]


async def test_a_fail_changes_nothing_but_the_check_and_a_retry_gets_fresh_questions_av9(
    sessions, graph_data, user_id, skill
):
    graph = with_topics(graph_data, 3)
    await fill_bank(sessions, skill, mc=4, eb=6)
    await new_goal(sessions, graph, user_id)
    check = await start(sessions, graph, user_id, skill)
    await submit(sessions, user_id, check, answers_to(check, option=1))
    before = await goal(sessions, graph, user_id)
    grader, _ = fake_grader("not_met")

    status = await grade(sessions, graph, check.id, grader)

    assert status == "graded"
    saved = await check_row(sessions, check.id)
    assert (saved.status, saved.score, saved.verdict) == ("graded", 0.0, "fail")
    assert await goal(sessions, graph, user_id) == before
    assert await entries(sessions, user_id) == []
    assert await verifications(sessions, user_id) == []
    retry = await start(sessions, graph, user_id, skill, at=NOW + MINUTE)
    assert {q.id for q in retry.questions}.isdisjoint(q.id for q in check.questions)


async def test_a_fail_keeps_an_earlier_verification_and_a_later_pass_keeps_the_first_v16_v17(
    sessions, skill_graph, user_id, skill
):
    await fill_bank(sessions, skill)
    await new_goal(sessions, skill_graph, user_id)
    met, _ = fake_grader("met")
    not_met, _ = fake_grader("not_met")
    for minutes, option, grader in ((0, 0, met), (1, 1, not_met), (2, 0, met)):
        at = NOW + minutes * MINUTE
        check = await start(sessions, skill_graph, user_id, skill, at=at)
        await submit(sessions, user_id, check, answers_to(check, option=option))
        await grade(sessions, skill_graph, check.id, grader, at=at)

    async with sessions() as session:
        history = await list_skill_checks(session, user_id, None, None, limit=10)
    assert [item.verdict for item in history.items] == ["pass", "fail", "pass"]
    assert await verifications(sessions, user_id) == [(skill, 1, NOW)]


async def test_a_pass_for_an_increment_that_became_obsolete_records_only_the_verification_v16(
    sessions, skill_graph, user_id, skill
):
    check = await submitted(sessions, skill_graph, user_id, skill)
    async with sessions() as session:
        exclusion = GoalAdjustment(skill, "exclusion")
        before = await set_adjustment(session, skill_graph, user_id, "current", exclusion)
    assert steps_of(before, skill) == [(None, "obsolete", None)]
    grader, _ = fake_grader("met")

    status = await grade(sessions, skill_graph, check.id, grader, at=GRADED_AT)

    assert status == "graded"
    assert (await check_row(sessions, check.id)).verdict == "pass"
    assert await verifications(sessions, user_id) == [(skill, 1, GRADED_AT)]
    assert await goal(sessions, skill_graph, user_id) == before
    assert await entries(sessions, user_id) == []


async def test_a_pass_with_no_active_goal_records_only_the_verification_v16(
    sessions, skill_graph, user_id, skill
):
    check = await submitted(sessions, skill_graph, user_id, skill)
    async with sessions.begin() as session:
        active = await session.scalar(select(GoalRow).where(GoalRow.user_id == user_id))
        active.status = "archived"
    grader, _ = fake_grader("met")

    await grade(sessions, skill_graph, check.id, grader, at=GRADED_AT)

    assert await verifications(sessions, user_id) == [(skill, 1, GRADED_AT)]
    assert await entries(sessions, user_id) == []
    async with sessions() as session:
        archived = await read_goal(session, skill_graph, user_id, active.id)
    assert steps_of(archived, skill) == [(None, "todo", None)]


async def test_a_pass_for_a_finished_increment_changes_no_step_v16(
    sessions, skill_graph, user_id, skill
):
    check = await submitted(sessions, skill_graph, user_id, skill)
    before = await goal(sessions, skill_graph, user_id)
    async with sessions() as session:
        done = await complete_step(
            session, skill_graph, user_id, "current", before.steps[0].id, NOW
        )
    grader, _ = fake_grader("met")

    await grade(sessions, skill_graph, check.id, grader, at=GRADED_AT)

    after = await goal(sessions, skill_graph, user_id)
    assert steps_of(after, skill) == [(None, "done", "user")]
    assert (after.revision, after.steps[0].completion) == (done.revision, done.steps[0].completion)
    assert after.steps[0].verified
    assert await verifications(sessions, user_id) == [(skill, 1, GRADED_AT)]


async def test_an_empty_or_one_word_answer_is_never_sent_to_the_grader_av6(
    sessions, skill_graph, user_id, skill
):
    await fill_bank(sessions, skill)
    await new_goal(sessions, skill_graph, user_id)
    check = await start(sessions, skill_graph, user_id, skill)
    eb1, eb2, _ = (question for question in check.questions[2:])
    answers = answers_to(check, text=None)
    answers += [
        answers_to(check, option=None, text="")[0],
        answers_to(check, option=None, text=" Hashing. ")[1],
    ]
    assert [answer.question for answer in answers[2:]] == [eb1.id, eb2.id]
    await submit(sessions, user_id, check, answers)
    grader, asked = fake_grader("met")

    status = await grade(sessions, skill_graph, check.id, grader)

    assert status == "graded"
    assert asked == []
    log = await check_log(sessions, check.id)
    assert [row.answer_text for row in log[2:]] == ["", " Hashing. ", None]
    for row in log[2:]:
        assert row.criteria == [
            {"id": criterion, "result": "not_met", "evidence": None, "reason": None}
            for criterion in K123
        ]
        assert (row.score, row.overridden_criteria, row.grader_retries) == (0.0, [], 0)
    saved = await check_row(sessions, check.id)
    # 2 MC right of 2 MC + 3 EB: (2 * 1.0) / 6.5.
    assert (saved.score, saved.verdict, saved.grading_review) == (
        pytest.approx(4 / 13),
        "fail",
        False,
    )


async def test_criteria_the_code_overrode_flag_the_check_for_grading_review_av12(
    sessions, skill_graph, user_id, skill, caplog
):
    check = await submitted(sessions, skill_graph, user_id, skill)
    grader, _ = fake_grader("met", overridden=("K1",))

    with caplog.at_level(logging.WARNING, logger=COMMANDS_LOGGER):
        status = await grade(sessions, skill_graph, check.id, grader)

    assert status == "graded"
    # The log says why, for whoever follows the flag up: one line per overridden answer.
    overrode = f"the code overrode the grader on K1: K1: {NOT_IN_THE_ANSWER}"
    assert [(record.levelname, record.getMessage()) for record in caplog.records] == [
        ("WARNING", f"Skill check {check.id}, question {question.id}: {overrode}")
        for question in check.questions[2:]
    ]
    saved = await check_row(sessions, check.id)
    # K1 is worth 2 of each Rubric's 4 points: (2 * 1.0 + 3 * 1.5 * 0.5) / 6.5.
    assert (saved.score, saved.verdict, saved.grading_review) == (
        pytest.approx(4.25 / 6.5),
        "fail",
        True,
    )
    log = await check_log(sessions, check.id)
    assert [(row.score, row.overridden_criteria, row.grader_retries) for row in log[2:]] == [
        (0.5, ["K1"], 1)
    ] * 3
    assert log[2].criteria == [
        {"id": "K1", "result": "not_assessed", "evidence": None, "reason": None},
        {"id": "K2", "result": "met", "evidence": EXPLAINED, "reason": None},
        {"id": "K3", "result": "met", "evidence": EXPLAINED, "reason": None},
    ]
    # The flag is for operators: the user's view doesn't have it.
    async with sessions() as session:
        view = await read_skill_check(session, user_id, check.id)
    assert "review" not in view.model_dump_json().lower()


async def test_an_unavailable_llm_leaves_the_check_pending_with_the_results_it_got_v20(
    sessions, graph_data, user_id, skill, caplog
):
    graph = with_topics(graph_data, 2)
    check = await submitted(sessions, graph, user_id, skill)
    before = await goal(sessions, graph, user_id)
    grader, asked = fake_grader("met", down_after=1)

    with caplog.at_level(logging.WARNING, logger=COMMANDS_LOGGER):
        status = await grade(sessions, graph, check.id, grader)

    assert status == "pending"
    assert asked == [EXPLAINED]
    # One error says which call got no response and why; the answers left weren't tried.
    unavailable = (
        f"Skill check {check.id}, question {check.questions[3].id}: "
        f"the grader is unavailable: {PROVIDER_DOWN}"
    )
    assert [(record.levelname, record.getMessage()) for record in caplog.records] == [
        ("ERROR", unavailable)
    ]
    saved = await check_row(sessions, check.id)
    assert (saved.status, saved.score, saved.verdict) == ("pending", None, None)
    assert saved.pending_fallback is True
    log = await check_log(sessions, check.id)
    assert [row.score for row in log] == [1.0, 1.0, 1.0, None, None]
    assert [row.criteria is None for row in log[2:]] == [False, True, True]
    assert await goal(sessions, graph, user_id) == before
    assert await verifications(sessions, user_id) == []
    async with sessions() as session:
        view = await read_skill_check(session, user_id, check.id)
    results = [question.model_dump()["result"] for question in view.questions[2:]]
    assert [result["criteria"] is None for result in results] == [False, True, True]


async def test_a_later_run_asks_only_for_the_missing_results_and_finishes_the_check_v20(
    sessions, skill_graph, user_id, skill
):
    check = await submitted(sessions, skill_graph, user_id, skill)
    down, _ = fake_grader("not_met", down_after=2)
    assert await grade(sessions, skill_graph, check.id, down) == "pending"
    still_down, never_asked = fake_grader(down_after=0)
    assert await grade(sessions, skill_graph, check.id, still_down) == "pending"
    back, asked = fake_grader("met")

    status = await grade(sessions, skill_graph, check.id, back, at=GRADED_AT)

    assert status == "graded"
    assert (never_asked, asked) == ([], [EXPLAINED])
    log = await check_log(sessions, check.id)
    # The two results the first run got are kept as they were.
    assert [row.score for row in log] == [1.0, 1.0, 0.0, 0.0, 1.0]
    saved = await check_row(sessions, check.id)
    # (2 * 1.0 + 1 * 1.5) / 6.5.
    assert (saved.status, saved.score, saved.verdict) == (
        "graded",
        pytest.approx(3.5 / 6.5),
        "fail",
    )
    assert saved.pending_fallback is True


async def test_answers_too_short_to_grade_get_their_result_while_the_llm_is_down_v12_v20(
    sessions, skill_graph, user_id, skill
):
    check = await submitted(sessions, skill_graph, user_id, skill, text="")
    grader, asked = fake_grader(down_after=0)

    status = await grade(sessions, skill_graph, check.id, grader)

    assert (status, asked) == ("graded", [])
    assert (await check_row(sessions, check.id)).pending_fallback is False


async def snapshot(sessions, graph, user_id, check_id):
    """Everything a grading run could change for the user."""
    saved = await check_row(sessions, check_id)
    log = await check_log(sessions, check_id)
    return (
        (saved.status, saved.score, saved.verdict, saved.grading_review, saved.pending_fallback),
        [(row.score, row.criteria, row.overridden_criteria, row.grader_retries) for row in log],
        await goal(sessions, graph, user_id),
        await entries(sessions, user_id),
        await verifications(sessions, user_id),
    )


async def test_running_the_job_twice_changes_nothing_the_second_time(
    sessions, skill_graph, user_id, skill
):
    check = await submitted(sessions, skill_graph, user_id, skill)
    first, _ = fake_grader("met")
    await grade(sessions, skill_graph, check.id, first)
    before = await snapshot(sessions, skill_graph, user_id, check.id)
    second, asked = fake_grader("not_met")

    status = await grade(sessions, skill_graph, check.id, second, at=GRADED_AT)

    assert status is None
    assert asked == []
    assert await snapshot(sessions, skill_graph, user_id, check.id) == before


async def test_a_run_that_finds_the_check_graded_meanwhile_writes_nothing(
    sessions, skill_graph, user_id, skill
):
    check = await submitted(sessions, skill_graph, user_id, skill)
    quick, _ = fake_grader("met")

    async def slow(prompt: str, rubric: Rubric, answer: str) -> ExplainBackGrading:
        # Another run of the job grades the whole check while this one waits for the LLM.
        if (await check_row(sessions, check.id)).status == "grading":
            await grade(sessions, skill_graph, check.id, quick)
        return await fake_grader("not_met")[0](prompt, rubric, answer)

    status = await grade(sessions, skill_graph, check.id, slow, at=GRADED_AT)

    assert status is None
    saved = await check_row(sessions, check.id)
    assert (saved.status, saved.score, saved.verdict) == ("graded", 1.0, "pass")
    assert [row.score for row in await check_log(sessions, check.id)] == [1.0] * 5
    assert await verifications(sessions, user_id) == [(skill, 1, NOW)]


@pytest.mark.parametrize("status", ["in_progress", "abandoned"])
async def test_a_check_that_wasnt_submitted_is_not_graded(
    sessions, skill_graph, user_id, skill, status
):
    await fill_bank(sessions, skill)
    await new_goal(sessions, skill_graph, user_id)
    check = await start(sessions, skill_graph, user_id, skill)
    if status == "abandoned":
        await start(sessions, skill_graph, user_id, skill, at=NOW + MINUTE)
    grader, asked = fake_grader("met")

    assert await grade(sessions, skill_graph, check.id, grader) is None

    assert asked == []
    assert (await check_row(sessions, check.id)).status == status


async def test_the_job_of_an_erased_user_ends_quietly_and_doesnt_bring_the_user_back(
    sessions, skill_graph, user_id, skill
):
    check = await submitted(sessions, skill_graph, user_id, skill)
    async with sessions() as session:
        await erase_user(session, user_id)
    grader, asked = fake_grader("met")

    status = await grade(sessions, skill_graph, check.id, grader)

    assert (status, asked) == (None, [])
    assert await nothing_left(sessions, user_id, check.id)


async def test_a_user_erased_while_the_llm_grades_gets_nothing_written_and_stays_erased(
    sessions, skill_graph, user_id, skill
):
    check = await submitted(sessions, skill_graph, user_id, skill)

    async def erasing(prompt: str, rubric: Rubric, answer: str) -> ExplainBackGrading:
        async with sessions() as session:
            await erase_user(session, user_id)
        return await fake_grader("met")[0](prompt, rubric, answer)

    status = await grade(sessions, skill_graph, check.id, erasing)

    assert status is None
    assert await nothing_left(sessions, user_id, check.id)


async def test_a_job_for_a_user_who_came_back_after_erasure_finds_its_check_gone(
    sessions, skill_graph, user_id, skill
):
    check = await submitted(sessions, skill_graph, user_id, skill)

    async def erasing(prompt: str, rubric: Rubric, answer: str) -> ExplainBackGrading:
        async with sessions() as session:
            await erase_user(session, user_id)
        await new_goal(sessions, skill_graph, user_id)
        return await fake_grader("met")[0](prompt, rubric, answer)

    status = await grade(sessions, skill_graph, check.id, erasing)

    assert status is None
    assert await check_gone(sessions, check.id)
    assert await verifications(sessions, user_id) == []
    assert steps_of(await goal(sessions, skill_graph, user_id), skill) == [(None, "todo", None)]


async def nothing_left(sessions, user_id, check_id) -> bool:
    async with sessions() as session:
        user = await session.get(UserRow, user_id)
    return (
        user is None
        and await check_gone(sessions, check_id)
        and await check_log(sessions, check_id) == []
        and await verifications(sessions, user_id) == []
        and await entries(sessions, user_id) == []
    )


async def test_the_job_asks_the_llm_outside_any_transaction_and_saves_under_the_user_lock(
    sessions, database_url, skill_graph, user_id, skill
):
    check = await submitted(sessions, skill_graph, user_id, skill)
    before = await snapshot(sessions, skill_graph, user_id, check.id)
    impatient = create_async_engine(
        database_url, poolclass=NullPool, connect_args={"options": "-c lock_timeout=100"}
    )
    grader, asked = fake_grader("met")
    try:
        async with sessions.begin() as holder:
            await lock_user(holder, user_id)
            with pytest.raises(OperationalError, match="lock timeout"):
                await grade(
                    async_sessionmaker(impatient, expire_on_commit=False),
                    skill_graph,
                    check.id,
                    grader,
                )
    finally:
        await impatient.dispose()

    # The grader was asked while another transaction held the lock; only the save waited for it.
    assert asked == [EXPLAINED] * 3
    assert await snapshot(sessions, skill_graph, user_id, check.id) == before


async def test_an_error_of_the_grader_that_isnt_an_outage_fails_the_job_and_saves_nothing(
    sessions, skill_graph, user_id, skill
):
    check = await submitted(sessions, skill_graph, user_id, skill)
    before = await snapshot(sessions, skill_graph, user_id, check.id)

    async def broken(prompt: str, rubric: Rubric, answer: str) -> ExplainBackGrading:
        raise RuntimeError(prompt, rubric, answer)

    with pytest.raises(RuntimeError):
        await grade(sessions, skill_graph, check.id, broken)

    assert await snapshot(sessions, skill_graph, user_id, check.id) == before


async def test_the_clock_is_read_when_the_results_are_saved_not_before_the_llm_is_asked(
    sessions, skill_graph, user_id, skill
):
    check = await submitted(sessions, skill_graph, user_id, skill)
    later = GRADED_AT + timedelta(hours=3)
    events = []

    async def slow(prompt: str, rubric: Rubric, answer: str) -> ExplainBackGrading:
        events.append("asked")
        return await fake_grader("met")[0](prompt, rubric, answer)

    def clock() -> datetime:
        events.append("clock")
        return later

    await grade_skill_check(sessions, skill_graph, slow, SCORING, check.id, clock)

    assert events == ["asked", "asked", "asked", "clock"]
    after = await goal(sessions, skill_graph, user_id)
    assert after.steps[0].completion.at == later
    assert await verifications(sessions, user_id) == [(skill, 1, later)]
