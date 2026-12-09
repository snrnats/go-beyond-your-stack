import asyncio
from dataclasses import replace

import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.wrapper import WrapperModel

from evals.grader_suite import Limits, grade_case
from evals.metering import Attempt, served_other_model, status_of
from evals.models import UnusableModelError, model_for
from evals.rows import ErrorRow, Row
from go_beyond_your_stack.skill_checks.llm import outage_model
from tests.grader_models import met, provider_down, scripted
from tests.unit.evals.factories import ANSWER, LIMITS, case

pytestmark = pytest.mark.anyio


async def graded(model_name: str, expected: str = "met met not_met") -> Row:
    outcome = (await grade_case(case(expected), 0, model_for(model_name), LIMITS)).outcome
    assert isinstance(outcome, Row)
    return outcome


async def test_the_oracle_gets_every_criterion_right():
    row = await graded("stub:oracle")

    assert [criterion.result for criterion in row.criteria] == ["met", "met", "not_met"]
    assert row.score == row.expected_score == pytest.approx(2 / 3)
    assert row.status == "ok"
    assert row.attempts == 1
    assert row.failed_attempts == 0
    assert row.tags == ("partial", "Docker", "level-2")


@pytest.mark.parametrize(
    ("stub", "results"),
    [("stub:always-met", ["met", "met", "met"]), ("stub:never-met", ["not_met"] * 3)],
)
async def test_a_constant_grader_is_wrong_where_the_labels_differ(stub, results):
    row = await graded(stub)

    assert [criterion.result for criterion in row.criteria] == results
    assert [criterion.expected for criterion in row.criteria] == ["met", "met", "not_met"]


async def test_output_the_code_overrides_is_a_scored_row_not_an_error():
    # Evidence that isn't in the answer, twice: the code makes the criterion not_assessed.
    invented = [met("K1", "words the answer never says"), met("K2", ANSWER), met("K3", ANSWER)]
    model, calls = scripted(invented)

    outcome = (await grade_case(case(), 0, lambda _case: model, LIMITS)).outcome

    assert isinstance(outcome, Row)
    assert [criterion.result for criterion in outcome.criteria] == ["not_assessed", "met", "met"]
    assert outcome.overridden == ("K1",)
    assert outcome.retries == 1
    assert outcome.attempts == len(calls) == 2


async def test_a_call_that_failed_and_was_retried_is_counted_and_traced():
    model, _ = scripted(provider_down(), [met("K1", ANSWER), met("K2", ANSWER), met("K3", ANSWER)])

    graded_case = await grade_case(case(), 0, lambda _case: model, LIMITS)

    assert isinstance(graded_case.outcome, Row)
    assert graded_case.outcome.attempts == 2
    assert graded_case.outcome.failed_attempts == 1
    assert "ModelUnavailableError" in str(graded_case.trace[0]["error"])
    assert "response" in graded_case.trace[1]


async def test_an_llm_that_is_down_gives_an_error_not_a_score():
    outcome = (await grade_case(case(), 0, lambda _case: outage_model(), LIMITS)).outcome

    assert isinstance(outcome, ErrorRow)
    assert outcome.failure == "serving_error"
    assert outcome.attempts == LIMITS.attempts


async def test_a_case_that_hangs_ends_at_the_ceiling():
    never = asyncio.Event()

    async def hang(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        await never.wait()
        raise AssertionError

    limits = Limits(effort="medium", timeout=5, attempts=1, retry_delay=0, ceiling=0.01)
    outcome = (await grade_case(case(), 0, lambda _case: FunctionModel(hang), limits)).outcome

    assert isinstance(outcome, ErrorRow)
    assert outcome.failure == "timeout"


class _AnsweredByAnother(WrapperModel):
    """A provider that answers with a model other than the one asked for."""

    async def request(self, *args, **kwargs) -> ModelResponse:
        response = await super().request(*args, **kwargs)
        return replace(response, model_name="some-fallback-model")


async def test_an_answer_from_another_model_is_an_error():
    model = _AnsweredByAnother(model_for("stub:oracle")(case()))

    outcome = (await grade_case(case(), 0, lambda _case: model, LIMITS)).outcome

    assert isinstance(outcome, ErrorRow)
    assert outcome.failure == "model_mismatch"
    assert "some-fallback-model" in outcome.detail


@pytest.mark.parametrize(
    ("served", "other"),
    [
        ("claude-opus-5-5", None),
        ("claude-opus-5-5-20260801", None),
        ("claude-opus-5", "claude-opus-5"),
        ("claude-opus-5-5-fast", "claude-opus-5-5-fast"),
        (None, None),
    ],
)
def test_only_the_model_asked_or_a_dated_name_of_it_may_answer(served, other):
    attempts = [Attempt(seconds=1, served_model=served)]

    assert served_other_model("claude-opus-5-5", attempts) == other


@pytest.mark.parametrize(
    ("finish_reasons", "status"),
    [
        (["stop"], "ok"),
        (["length"], "truncated"),
        (["content_filter"], "refused"),
        # The last response decides: a first one that was cut off was asked again.
        (["length", "stop"], "ok"),
        ([], "ok"),
    ],
)
def test_the_status_of_a_case_is_read_from_the_models_last_response(finish_reasons, status):
    attempts = [Attempt(seconds=1, finish_reason=reason) for reason in finish_reasons]

    assert status_of(attempts) == status


async def test_the_effort_and_timeout_of_the_limits_reach_the_model():
    seen = []

    def respond(_messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        seen.append(info.model_settings)
        judged = [met(criterion, ANSWER) for criterion in ("K1", "K2", "K3")]
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"criteria": judged})])

    limits = Limits(effort="low", timeout=5, attempts=1, retry_delay=0, ceiling=5)
    await grade_case(case(), 0, lambda _case: FunctionModel(respond), limits)

    assert seen[0]["anthropic_effort"] == "low"
    assert seen[0]["timeout"] == limits.timeout


async def test_a_call_that_runs_out_of_time_is_kept_as_an_attempt():
    never = asyncio.Event()

    async def hang(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        await never.wait()
        raise AssertionError

    limits = Limits(effort="medium", timeout=0.01, attempts=2, retry_delay=0, ceiling=5)
    graded = await grade_case(case(), 0, lambda _case: FunctionModel(hang), limits)

    assert isinstance(graded.outcome, ErrorRow)
    assert graded.outcome.failure == "serving_error"
    assert graded.outcome.attempts == 2
    assert len(graded.trace) == 2


@pytest.mark.parametrize("name", ["stub:unknown", "no-such-provider:model"])
def test_a_model_that_cant_be_asked_is_refused_before_any_case(name):
    with pytest.raises(UnusableModelError):
        model_for(name)
