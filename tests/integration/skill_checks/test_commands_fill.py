"""`fill_question_bank` against a real database, with generators, a solver and a grader that
need no LLM. Each test fills the bank for skills of its own (`check_graph_data`).
"""

import asyncio
import logging
import random
from collections.abc import Mapping, Sequence

import pytest
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from go_beyond_your_stack.skill_checks.commands import fill_question_bank
from go_beyond_your_stack.skill_checks.generator import (
    GenerationRequest,
    explain_back_agent,
    make_generator,
    make_solver,
    multiple_choice_agent,
)
from go_beyond_your_stack.skill_checks.grader import make_grader
from go_beyond_your_stack.skill_checks.grading import (
    CriterionOutcome,
    CriterionResult,
    ExplainBackGrading,
)
from go_beyond_your_stack.skill_checks.llm import LlmUnavailableError, outage_model
from go_beyond_your_stack.skill_checks.models import QuestionRow
from go_beyond_your_stack.skill_checks.question_bank import (
    Counts,
    ExplainBackDraft,
    FillReport,
    MultipleChoiceDraft,
    multiple_choice_of,
)
from go_beyond_your_stack.skill_checks.questions import MultipleChoice, Rubric
from go_beyond_your_stack.skill_graph.loader import parse_skill_graph
from tests.integration.skill_checks.helpers import NOW, PROVIDER_DOWN, fill_bank
from tests.question_bank import (
    RIGHT,
    STRONG,
    WEAK,
    explain_back_draft,
    multiple_choice_draft,
    rubric,
)

pytestmark = pytest.mark.anyio

DOWN = LlmUnavailableError(PROVIDER_DOWN)


def fake_generator(drafts: Sequence[dict] | Exception, draft_type):
    """A generator that writes `drafts` whatever it is asked for, or fails with them, and the
    `(request, count)` of each call it got.
    """
    asked: list[tuple[GenerationRequest, int]] = []

    async def generate(request: GenerationRequest, count: int):
        asked.append((request, count))
        if isinstance(drafts, Exception):
            raise drafts
        return [draft_type.model_validate(draft) for draft in drafts]

    return generate, asked


def fake_solver(answers: Mapping[str, int | Exception] | None = None):
    """A solver that picks the right option of a `multiple_choice_draft`, and the `(prompt,
    option texts)` of each call it got. `answers` gives, by prompt, another option to pick or
    the failure to raise.
    """
    asked: list[tuple[str, list[str]]] = []

    async def solver(prompt: str, options: Sequence[str]) -> int:
        asked.append((prompt, list(options)))
        answer = (answers or {}).get(prompt, list(options).index(RIGHT))
        if isinstance(answer, Exception):
            raise answer
        return answer

    return solver, asked


def fake_grader(gradings: Mapping[tuple[str, str], CriterionOutcome | Exception] | None = None):
    """A grader that finds every Criterion met in the strong answer of an `explain_back_draft`
    and none in the weak one, and the `(prompt, answer)` of each call it got. `gradings` gives,
    by `(prompt, answer)`, another outcome for every Criterion or the failure to raise.
    """
    asked: list[tuple[str, str]] = []

    async def grader(prompt: str, rubric: Rubric, answer: str) -> ExplainBackGrading:
        asked.append((prompt, answer))
        outcome = (gradings or {}).get((prompt, answer), "met" if answer == STRONG else "not_met")
        if isinstance(outcome, Exception):
            raise outcome
        return ExplainBackGrading(
            tuple(CriterionResult(id=criterion.id, result=outcome) for criterion in rubric.criteria)
        )

    return grader, asked


def seeded(seed: int = 0) -> random.Random:
    return random.Random(seed)  # noqa: S311 - a shuffle, not a secret


async def fill(
    sessions,
    graph,
    skill: int,
    mc: Sequence[dict] | Exception = (),
    eb: Sequence[dict] | Exception = (),
    **changes,
) -> FillReport:
    """Fill the bank for `(skill, 1)` at `NOW` from the drafts `mc` and `eb`, asking for as
    many questions as there are drafts, with the random source `seeded(0)`.

    `changes` may give other `requested` counts, another `seed`, and by the names
    `fill_question_bank` gives them, edges to replace the fakes that stand in for the LLM.
    """
    drafted = Counts(
        mc=0 if isinstance(mc, Exception) else len(mc),
        eb=0 if isinstance(eb, Exception) else len(eb),
    )
    arguments = {
        "generate_multiple_choice": fake_generator(mc, MultipleChoiceDraft)[0],
        "generate_explain_back": fake_generator(eb, ExplainBackDraft)[0],
        "solver": fake_solver()[0],
        "grader": fake_grader()[0],
        "requested": drafted,
        "rng": seeded(changes.pop("seed", 0)),
        **changes,
    }
    return await fill_question_bank(
        sessions, graph, skill_id=skill, level=1, clock=lambda: NOW, **arguments
    )


async def banked(sessions, skill: int) -> list[QuestionRow]:
    """The bank's questions for a skill: the MC ones, then the EB ones, each kind by prompt."""
    async with sessions() as session:
        rows = await session.scalars(
            select(QuestionRow)
            .where(QuestionRow.skill_id == skill)
            .order_by(QuestionRow.kind.desc(), QuestionRow.prompt)
        )
        return list(rows)


def prompts(rows) -> list[str]:
    return [row.prompt for row in rows]


def counts(mc: int = 0, eb: int = 0) -> Counts:
    return Counts(mc=mc, eb=eb)


async def test_a_fill_stores_only_the_questions_that_pass_and_counts_the_rest_av1(
    sessions, skill_graph, skill
):
    three_options = multiple_choice_draft("MC with 3 options")
    del three_options["options"][3]
    solver, _ = fake_solver({"MC the solver gets wrong": 0})
    grader, _ = fake_grader(
        {("EB with a weak strong answer", STRONG): "not_met", ("EB too easy", WEAK): "met"}
    )

    report = await fill(
        sessions,
        skill_graph,
        skill,
        mc=[
            multiple_choice_draft("  MC kept\n", correct=2),
            three_options,
            multiple_choice_draft("MC the solver gets wrong", correct=1),
            multiple_choice_draft("MC kept too"),
        ],
        eb=[
            explain_back_draft("EB kept", points=(3, 1, 1, 2)),
            explain_back_draft("EB with 2 criteria", points=(1, 1)),
            explain_back_draft("EB with a weak strong answer"),
            explain_back_draft("EB too easy"),
            explain_back_draft("EB with a one-word answer", weak="No."),
        ],
        solver=solver,
        grader=grader,
        seed=3,
    )

    assert report == FillReport(
        requested=counts(mc=4, eb=5),
        stored=counts(mc=2, eb=1),
        rejected=counts(mc=2, eb=4),
        errors=counts(),
    )
    rows = await banked(sessions, skill)
    assert [(row.kind, row.prompt) for row in rows] == [
        ("mc", "MC kept"),
        ("mc", "MC kept too"),
        ("eb", "EB kept"),
    ]
    # The first prompt was drafted with whitespace around it, and is stored without.
    assert {(row.skill_id, row.level, row.created_at) for row in rows} == {(skill, 1, NOW)}
    assert len({row.id for row in rows}) == 3
    # AV1: what is stored is what the content types of V1 hold, and nothing else.
    kept, kept_too, explain_back = rows
    for row, correct in ((kept, 2), (kept_too, 0)):
        options = MultipleChoice.model_validate(row.content).options
        assert sorted((option.model_dump() for option in options), key=str) == sorted(
            multiple_choice_draft(correct=correct)["options"], key=str
        )
    # The Criteria got their ids from the code, and the reference answers stayed behind.
    assert Rubric.model_validate(explain_back.content)
    assert explain_back.content == rubric(points=(3, 1, 1, 2))


async def test_the_options_are_stored_as_shuffled_and_the_solver_sees_that_order_without_a_key_v3(
    sessions, skill_graph, skill
):
    drafts = [multiple_choice_draft(f"MC {number}") for number in (1, 2, 3)]
    solver, asked = fake_solver()

    await fill(sessions, skill_graph, skill, mc=drafts, solver=solver, seed=11)

    # The same random source, used for one draft after another, gives the same orders.
    rng = seeded(11)
    shuffled = [
        multiple_choice_of(MultipleChoiceDraft.model_validate(draft), rng) for draft in drafts
    ]
    rows = await banked(sessions, skill)
    assert [MultipleChoice.model_validate(row.content) for row in rows] == shuffled
    assert any(not row.content["options"][0]["correct"] for row in rows)
    # The solver got the prompt and the option texts, in the order stored: its whole request.
    assert asked == [
        (row.prompt, [option["text"] for option in row.content["options"]]) for row in rows
    ]


async def test_the_generators_get_the_increment_and_the_prompts_it_already_has_banked_v2(
    sessions, graph_data, skill
):
    graph_data["topics"] = [
        {"id": "t2", "skill": skill, "level": 1, "order": 2, "title": "Second", "minutes": 20},
        {
            "id": "t1",
            "skill": skill,
            "level": 1,
            "order": 1,
            "title": "First",
            "minutes": 15,
            "summary": "Where it starts",
        },
        {"id": "t3", "skill": skill, "level": 2, "order": 1, "title": "Later", "minutes": 20},
    ]
    graph = parse_skill_graph(graph_data)
    await fill_bank(sessions, skill, 1, mc=1, eb=1)
    await fill_bank(sessions, skill, 2, mc=1, eb=0)
    generate_mc, mc_asked = fake_generator([multiple_choice_draft()], MultipleChoiceDraft)
    generate_eb, eb_asked = fake_generator([explain_back_draft()], ExplainBackDraft)

    await fill(
        sessions,
        graph,
        skill,
        requested=counts(mc=1, eb=2),
        generate_multiple_choice=generate_mc,
        generate_explain_back=generate_eb,
    )

    ((request, mc_count),) = mc_asked
    assert (request.skill, request.level, request.level_name) == ("Skill", 1, "Basic")
    assert request.level_description == "Knows the basics."
    assert [(topic.title, topic.summary) for topic in request.topics] == [
        ("First", "Where it starts"),
        ("Second", None),
    ]
    # Of this increment only, whatever their kind.
    assert sorted(request.banked_prompts) == ["EB question 1", "MC question 1"]
    assert (mc_count, eb_asked) == (1, [(request, 2)])


async def test_a_failed_generation_call_makes_every_question_of_its_kind_an_error_av2(
    sessions, skill_graph, skill
):
    solver, solver_asked = fake_solver()

    report = await fill(
        sessions,
        skill_graph,
        skill,
        mc=DOWN,
        eb=[explain_back_draft("EB 1"), explain_back_draft("EB 2")],
        requested=counts(mc=3, eb=2),
        solver=solver,
    )

    assert report == FillReport(
        requested=counts(mc=3, eb=2),
        stored=counts(eb=2),
        rejected=counts(),
        errors=counts(mc=3),
    )
    assert prompts(await banked(sessions, skill)) == ["EB 1", "EB 2"]
    assert solver_asked == []


async def test_a_failed_validation_call_makes_its_question_an_error_and_keeps_the_rest_av2(
    sessions, skill_graph, skill
):
    solver, _ = fake_solver({"MC 2": DOWN})
    # No response for EB 1 and EB 3, and for EB 4 output so unusable that nothing is assessed.
    grader, _ = fake_grader(
        {
            ("EB 1", STRONG): DOWN,
            ("EB 3", WEAK): DOWN,
            ("EB 4", STRONG): "not_assessed",
        }
    )

    report = await fill(
        sessions,
        skill_graph,
        skill,
        mc=[multiple_choice_draft(f"MC {number}") for number in (1, 2, 3)],
        eb=[explain_back_draft(f"EB {number}") for number in (1, 2, 3, 4)],
        solver=solver,
        grader=grader,
    )

    assert report == FillReport(
        requested=counts(mc=3, eb=4),
        stored=counts(mc=2, eb=1),
        rejected=counts(),
        errors=counts(mc=1, eb=3),
    )
    # A question whose validation didn't finish didn't pass V3: it isn't stored.
    assert prompts(await banked(sessions, skill)) == ["MC 1", "MC 3", "EB 2"]


async def test_with_the_llm_down_a_fill_ends_in_a_report_and_stores_nothing_av2_v21(
    sessions, skill_graph, skill
):
    def made(make, *agent):
        return make(*agent, outage_model(), effort="high", timeout=5, attempts=2, retry_delay=0)

    report = await fill(
        sessions,
        skill_graph,
        skill,
        requested=counts(mc=2, eb=3),
        generate_multiple_choice=made(make_generator, multiple_choice_agent),
        generate_explain_back=made(make_generator, explain_back_agent),
        solver=made(make_solver),
        grader=made(make_grader),
    )

    assert report == FillReport(
        requested=counts(mc=2, eb=3),
        stored=counts(),
        rejected=counts(),
        errors=counts(mc=2, eb=3),
    )
    assert await banked(sessions, skill) == []


async def test_questions_the_generator_didnt_write_are_errors_and_extra_ones_are_dropped_v4(
    sessions, skill_graph, skill
):
    grader, grader_asked = fake_grader()

    report = await fill(
        sessions,
        skill_graph,
        skill,
        mc=[multiple_choice_draft("MC 1")],
        eb=[explain_back_draft(f"EB {number}") for number in (1, 2, 3)],
        requested=counts(mc=3, eb=2),
        grader=grader,
    )

    assert report == FillReport(
        requested=counts(mc=3, eb=2),
        stored=counts(mc=1, eb=2),
        rejected=counts(),
        errors=counts(mc=2),
    )
    assert prompts(await banked(sessions, skill)) == ["MC 1", "EB 1", "EB 2"]
    assert "EB 3" not in {prompt for prompt, _ in grader_asked}


async def test_a_kind_nobody_asked_for_is_never_generated(sessions, skill_graph, skill):
    generate_mc, mc_asked = fake_generator([multiple_choice_draft()], MultipleChoiceDraft)
    generate_eb, eb_asked = fake_generator([explain_back_draft()], ExplainBackDraft)

    report = await fill(
        sessions,
        skill_graph,
        skill,
        requested=counts(eb=1),
        generate_multiple_choice=generate_mc,
        generate_explain_back=generate_eb,
    )

    assert report == FillReport(
        requested=counts(eb=1), stored=counts(eb=1), rejected=counts(), errors=counts()
    )
    assert (mc_asked, len(eb_asked)) == ([], 1)
    assert prompts(await banked(sessions, skill)) == ["EB draft"]


async def test_the_reference_answers_are_graded_like_a_users_and_never_stored_v3(
    sessions, skill_graph, skill
):
    grader, asked = fake_grader({("EB failing", STRONG): "not_met"})

    await fill(
        sessions,
        skill_graph,
        skill,
        eb=[explain_back_draft("EB kept"), explain_back_draft("EB failing")],
        grader=grader,
    )

    # The weak answer isn't worth a call once the strong one failed.
    assert sorted(asked) == sorted([("EB kept", STRONG), ("EB kept", WEAK), ("EB failing", STRONG)])
    (row,) = await banked(sessions, skill)
    assert (row.prompt, row.content) == ("EB kept", rubric())


async def test_a_draft_that_repeats_a_prompt_is_rejected_without_being_validated_v2(
    sessions, skill_graph, skill
):
    # The bank has "MC question 1" and "EB question 1" for the increment.
    await fill_bank(sessions, skill, 1, mc=1, eb=1)
    solver, solver_asked = fake_solver()
    grader, grader_asked = fake_grader()

    report = await fill(
        sessions,
        skill_graph,
        skill,
        mc=[
            multiple_choice_draft(" mc  QUESTION 1\n"),
            multiple_choice_draft("New question"),
            multiple_choice_draft("New question", correct=2),
        ],
        eb=[
            explain_back_draft("EB question 1"),
            explain_back_draft("new  question"),
            explain_back_draft("Another new question"),
        ],
        solver=solver,
        grader=grader,
    )

    # Rejected: a banked prompt, an earlier draft's, and an earlier draft's of the other kind.
    assert report == FillReport(
        requested=counts(mc=3, eb=3),
        stored=counts(mc=1, eb=1),
        rejected=counts(mc=2, eb=2),
        errors=counts(),
    )
    assert sorted(prompts(await banked(sessions, skill))) == [
        "Another new question",
        "EB question 1",
        "MC question 1",
        "New question",
    ]
    # No LLM call was spent on a repeat.
    assert [prompt for prompt, _ in solver_asked] == ["New question"]
    assert {prompt for prompt, _ in grader_asked} == {"Another new question"}


async def test_a_validation_that_fails_unforeseen_is_its_questions_error_alone_av2(
    sessions, skill_graph, skill, caplog
):
    solver, _ = fake_solver({"MC 2": RuntimeError("a bug in the solver")})
    grader, _ = fake_grader({("EB 1", WEAK): KeyError("a bug in the grader")})

    with caplog.at_level(logging.ERROR):
        report = await fill(
            sessions,
            skill_graph,
            skill,
            mc=[multiple_choice_draft(f"MC {number}") for number in (1, 2, 3)],
            eb=[explain_back_draft(f"EB {number}") for number in (1, 2)],
            solver=solver,
            grader=grader,
        )

    # The questions validated beside them, and paid for, are stored all the same.
    assert report == FillReport(
        requested=counts(mc=3, eb=2),
        stored=counts(mc=2, eb=1),
        rejected=counts(),
        errors=counts(mc=1, eb=1),
    )
    assert prompts(await banked(sessions, skill)) == ["MC 1", "MC 3", "EB 2"]
    # With their tracebacks in the log: nobody mapped these failures to a message.
    assert sorted(
        (record.getMessage(), type(record.exc_info[1]))
        for record in caplog.records
        if record.exc_info
    ) == [
        ("Validating the question 'EB 1' failed", KeyError),
        ("Validating the question 'MC 2' failed", RuntimeError),
    ]


async def test_a_fill_whose_write_fails_stores_nothing(database_url, sessions, skill_graph, skill):
    engine = create_async_engine(database_url, poolclass=NullPool)

    # The questions reach the database, and the commit that would keep them never does.
    @event.listens_for(engine.sync_engine, "commit")
    def fail(connection) -> None:
        del connection
        msg = "the database went away"
        raise ConnectionError(msg)

    with pytest.raises(ConnectionError, match="the database went away"):
        await fill(
            async_sessionmaker(engine, expire_on_commit=False),
            skill_graph,
            skill,
            mc=[multiple_choice_draft("MC 1"), multiple_choice_draft("MC 2")],
            eb=[explain_back_draft("EB 1")],
        )
    await engine.dispose()

    assert await banked(sessions, skill) == []


async def test_drafts_are_validated_a_few_at_a_time_and_never_more_than_four(
    sessions, skill_graph, skill
):
    running, peak = 0, 0

    async def solver(prompt: str, options: Sequence[str]) -> int:
        nonlocal running, peak
        del prompt
        running += 1
        peak = max(peak, running)
        # Hand over to the validations that may run now, without waiting for any of them.
        await asyncio.sleep(0)
        running -= 1
        return list(options).index(RIGHT)

    report = await fill(
        sessions,
        skill_graph,
        skill,
        mc=[multiple_choice_draft(f"MC {number}") for number in range(12)],
        solver=solver,
    )

    assert report.stored == counts(mc=12)
    assert 1 < peak <= 4


async def test_a_skill_outside_the_graph_cant_be_filled(sessions, skill_graph, other_skill):
    generate_mc, asked = fake_generator([multiple_choice_draft()], MultipleChoiceDraft)

    with pytest.raises(ValueError, match="Unknown skill id"):
        await fill(
            sessions,
            skill_graph,
            other_skill + 1,
            requested=counts(mc=1),
            generate_multiple_choice=generate_mc,
        )

    assert asked == []
