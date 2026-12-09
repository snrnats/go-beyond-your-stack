"""The generator and the solver against scripted models: what they send, and what they make
of the output or of none.
"""

import functools

import pytest
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from go_beyond_your_stack.skill_checks.generator import (
    EXPLAIN_BACK_INSTRUCTIONS,
    MULTIPLE_CHOICE_INSTRUCTIONS,
    SOLVER_INSTRUCTIONS,
    GenerationRequest,
    explain_back_agent,
    make_generator,
    make_solver,
    multiple_choice_agent,
)
from go_beyond_your_stack.skill_checks.llm import LlmUnavailableError, outage_model
from go_beyond_your_stack.skill_checks.question_bank import ExplainBackDraft, MultipleChoiceDraft
from go_beyond_your_stack.skill_graph.graph import Topic
from tests.grader_models import provider_down, requested, scripted
from tests.question_bank import (
    RIGHT,
    STRONG,
    WEAK,
    explain_back_draft,
    multiple_choice_draft,
)

pytestmark = pytest.mark.anyio

TOPICS = (
    Topic("ts-why", skill=2, level=1, order=1, title="Why TypeScript", minutes=15, summary="Types"),
    Topic("ts-types", skill=2, level=1, order=2, title="Basic types", minutes=20),
)
WITH_TOPICS = GenerationRequest(
    "TypeScript", level=1, level_name="Basic", level_description="Knows the basics.", topics=TOPICS
)
NO_TOPICS = GenerationRequest("Docker", level=3, level_name="Advanced")
MC_DRAFTS = {"questions": [multiple_choice_draft("What is a type?")]}
EB_DRAFTS = {"questions": [explain_back_draft("Why use types?")]}
OPTIONS = ["A sorted array", RIGHT, "A linked list", "A stack"]
make_multiple_choice_generator = functools.partial(make_generator, multiple_choice_agent)
make_explain_back_generator = functools.partial(make_generator, explain_back_agent)
# The edges under test: how to make each, and an output its model may give.
EDGES = [
    pytest.param(make_multiple_choice_generator, MC_DRAFTS, id="mc generator"),
    pytest.param(make_explain_back_generator, EB_DRAFTS, id="eb generator"),
    pytest.param(make_solver, {"option": 1}, id="solver"),
]


def made(make, model, *, attempts: int = 3):
    return make(model, timeout=5, attempts=attempts, retry_delay=0)


async def ask(make, model, *, attempts: int = 3):
    """Call the edge `make` makes, with a request fit for it."""
    edge = made(make, model, attempts=attempts)
    if make is make_solver:
        return await edge("Which structure does a hash map use?", OPTIONS)
    return await edge(WITH_TOPICS, 1)


async def test_the_generator_writes_from_the_increments_topics_v2():
    model, calls = scripted(MC_DRAFTS)

    drafts = await made(make_multiple_choice_generator, model)(WITH_TOPICS, 3)

    assert drafts == [MultipleChoiceDraft.model_validate(multiple_choice_draft("What is a type?"))]
    (request,) = calls[0]
    assert request.instructions == MULTIPLE_CHOICE_INSTRUCTIONS.strip()
    assert requested(calls[0]) == (
        "Write 3 questions for this skill increment.\n"
        "\n"
        "Skill: TypeScript\n"
        "Level to reach: 1 (Basic)\n"
        "What a developer at this level can do: Knows the basics.\n"
        "\n"
        "Topics that lead to this level; write the questions from them:\n"
        "- Why TypeScript: Types\n"
        "- Basic types"
    )


async def test_with_no_topics_the_generator_writes_from_the_skill_and_the_level_v2():
    model, calls = scripted(EB_DRAFTS)

    await made(make_explain_back_generator, model)(NO_TOPICS, 1)

    assert requested(calls[0]) == (
        "Write 1 question for this skill increment.\n"
        "\n"
        "Skill: Docker\n"
        "Level to reach: 3 (Advanced)\n"
        "\n"
        "No topics are curated for this increment: write the questions from the skill and the"
        " level alone."
    )


async def test_the_generator_is_told_the_banked_prompts_and_not_to_repeat_them_v2():
    model, calls = scripted(MC_DRAFTS)
    banked = ("What does `tsc` do?", "Why does an index slow down writes?")
    request = GenerationRequest("TypeScript", 1, "Basic", topics=TOPICS, banked_prompts=banked)

    await made(make_multiple_choice_generator, model)(request, 2)

    assert requested(calls[0]).endswith(
        "\n\nQuestions already in the bank; don't repeat or rephrase them:\n"
        "- What does `tsc` do?\n"
        "- Why does an index slow down writes?"
    )
    for instructions in (MULTIPLE_CHOICE_INSTRUCTIONS, EXPLAIN_BACK_INSTRUCTIONS):
        assert "Never repeat or rephrase a question listed as already in the bank." in instructions


async def test_an_explain_back_draft_comes_with_its_two_reference_answers_v3():
    model, calls = scripted(EB_DRAFTS)

    (draft,) = await made(make_explain_back_generator, model)(WITH_TOPICS, 1)

    assert draft == ExplainBackDraft.model_validate(explain_back_draft("Why use types?"))
    assert (draft.strong_answer, draft.weak_answer) == (STRONG, WEAK)
    # The code numbers the Criteria: the generator writes no ids.
    assert [criterion.model_dump() for criterion in draft.criteria] == [
        {"text": "Criterion 1", "points": 2},
        {"text": "Criterion 2", "points": 1},
        {"text": "Criterion 3", "points": 1},
    ]
    (request,) = calls[0]
    assert request.instructions == EXPLAIN_BACK_INSTRUCTIONS.strip()


async def test_a_draft_the_bank_cant_hold_still_matches_the_declared_schema_v2():
    # 3 options, and a wrong one without its misconception: for the code to reject, one draft
    # at a time (`multiple_choice_of`), not for the schema to lose the whole output over.
    malformed = multiple_choice_draft("Malformed")
    malformed["options"] = [{"text": "Only", "correct": False}, *malformed["options"][:2]]
    model, calls = scripted({"questions": [malformed, multiple_choice_draft("Fine")]})

    drafts = await made(make_multiple_choice_generator, model)(WITH_TOPICS, 2)

    assert [(draft.prompt, len(draft.options)) for draft in drafts] == [
        ("Malformed", 3),
        ("Fine", 4),
    ]
    assert len(calls) == 1


async def test_the_solver_sees_the_prompt_and_the_option_texts_and_nothing_else_v3():
    model, calls = scripted({"option": 1})

    chosen = await made(make_solver, model)("Which structure does a hash map use?", OPTIONS)

    assert chosen == 1
    (request,) = calls[0]
    assert request.instructions == SOLVER_INSTRUCTIONS.strip()
    # The whole request: the options by index, in the order given; no key, no misconception.
    assert requested(calls[0]) == (
        "Question:\n"
        "Which structure does a hash map use?\n"
        "\n"
        "Options:\n"
        "0: A sorted array\n"
        f"1: {RIGHT}\n"
        "2: A linked list\n"
        "3: A stack"
    )


async def test_the_solver_is_asked_deterministically_and_within_the_timeout_v18():
    seen = []

    def respond(_messages, info):
        seen.append(info.model_settings)
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"option": 0})])

    await ask(make_solver, FunctionModel(respond))

    (settings,) = seen
    assert (settings["temperature"], settings["timeout"]) == (0, 5)


async def test_the_generator_is_asked_within_the_timeout_v18():
    seen = []

    def respond(_messages, info):
        seen.append(info.model_settings)
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, MC_DRAFTS)])

    await ask(make_multiple_choice_generator, FunctionModel(respond))

    # The sampling is left to the model: drafts should differ from one fill to the next.
    (settings,) = seen
    assert settings["timeout"] == 5
    assert "temperature" not in settings


@pytest.mark.parametrize(("make", "valid"), EDGES)
async def test_output_that_fails_the_schema_is_sent_back_once_v2(make, valid):
    model, calls = scripted({"verdict": "pass"}, valid)

    await ask(make, model)

    assert len(calls) == 2


@pytest.mark.parametrize(
    ("make", "unusable"),
    [
        pytest.param(make_multiple_choice_generator, {"questions": "none"}, id="mc generator"),
        pytest.param(
            make_explain_back_generator, {"questions": [{"prompt": "Why?"}]}, id="eb generator"
        ),
        pytest.param(make_solver, {"option": 4}, id="solver: no such option"),
    ],
)
async def test_output_that_fails_the_schema_twice_is_nothing_to_go_on_v2(make, unusable):
    model, calls = scripted(unusable)

    with pytest.raises(LlmUnavailableError, match="The output was unusable twice"):
        await ask(make, model)

    assert len(calls) == 2


@pytest.mark.parametrize(("make", "valid"), EDGES)
async def test_no_response_is_retried_up_to_the_configured_attempts_v18(make, valid):
    del valid
    model, calls = scripted(provider_down())

    with pytest.raises(LlmUnavailableError, match="The provider is down"):
        await ask(make, model, attempts=3)

    assert len(calls) == 3


@pytest.mark.parametrize(("make", "valid"), EDGES)
async def test_a_response_after_a_retry_is_used_normally_v18(make, valid):
    model, calls = scripted(provider_down(), valid)

    assert await ask(make, model, attempts=2) is not None
    assert len(calls) == 2


async def test_an_error_that_waiting_wont_fix_fails_at_once_v18():
    model, calls = scripted(ModelHTTPError(401, "scripted", {"error": "invalid x-api-key"}))

    with pytest.raises(LlmUnavailableError, match="ModelHTTPError: status_code: 401"):
        await ask(make_solver, model, attempts=3)

    assert len(calls) == 1


@pytest.mark.parametrize(("make", "valid"), EDGES)
async def test_the_simulated_outage_fails_every_call_v21(make, valid):
    del valid

    with pytest.raises(LlmUnavailableError, match="Simulated LLM outage"):
        await ask(make, outage_model(), attempts=2)


@pytest.mark.parametrize(("make", "valid"), EDGES)
async def test_a_model_that_cant_be_resolved_is_a_failed_call_not_a_crash(make, valid):
    del valid

    # As a model whose API key is missing is; a provider nobody has fails on every machine.
    with pytest.raises(LlmUnavailableError, match="'no-such-provider:model' can't be used"):
        await ask(make, "no-such-provider:model")
