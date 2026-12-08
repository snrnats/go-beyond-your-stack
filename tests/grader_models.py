"""Scripted models that stand in for the LLM behind the grader, in the tests of every layer.

Each is a pydantic-ai `FunctionModel`: no network, and the same output for the same input.
"""

import re
from collections.abc import Callable, Sequence

from pydantic_ai.exceptions import ModelUnavailableError
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart, UserPromptPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

# The grader's request: the Rubric's Criteria as `- K1: text`, and the answer between two tags.
_CRITERION = re.compile(r"^- (K\d+): ", re.MULTILINE)
_ANSWER = re.compile(r"<(answer-[0-9a-f]{12})>\n(.*)\n</\1>", re.DOTALL)


def met(criterion: str, evidence: str | None) -> dict:
    return {"id": criterion, "met": True, "evidence": evidence}


def not_met(criterion: str, reason: str | None) -> dict:
    return {"id": criterion, "met": False, "reason": reason}


def provider_down() -> ModelUnavailableError:
    return ModelUnavailableError("scripted", "The provider is down")


def scripted(*outputs: list[dict] | dict | Exception) -> tuple[FunctionModel, list[list]]:
    """A model that answers its calls with `outputs` in turn, the last one for ever, and the
    messages of each call it got.

    An output is the Judgements of one answer, a whole output of some other shape, or an
    exception to raise instead of responding.
    """
    calls: list[list[ModelMessage]] = []

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        calls.append(messages)
        output = outputs[min(len(calls), len(outputs)) - 1]
        if isinstance(output, Exception):
            raise output
        arguments = {"criteria": output} if isinstance(output, list) else output
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, arguments)])

    return FunctionModel(respond), calls


def judging(judge: Callable[[str, str], dict]) -> FunctionModel:
    """A model that judges every Criterion of the request with `judge(criterion id, answer)`."""

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        request = requested(messages)
        answer = answer_in(request)
        criteria = [judge(criterion, answer) for criterion in _CRITERION.findall(request)]
        return ModelResponse(
            parts=[ToolCallPart(info.output_tools[0].name, {"criteria": criteria})]
        )

    return FunctionModel(respond)


def all_met() -> FunctionModel:
    """A model that finds every Criterion met, quoting the whole answer."""
    return judging(met)


def none_met() -> FunctionModel:
    """A model that finds no Criterion met, with a reason that names the Criterion."""
    return judging(lambda criterion, _: not_met(criterion, f"Your answer misses {criterion}."))


def requested(messages: Sequence[ModelMessage]) -> str:
    """The text of the grading request that opens a call's messages."""
    part = messages[0].parts[0]
    assert isinstance(part, UserPromptPart)
    return str(part.content)


def answer_in(request: str) -> str:
    """The answer a grading request delimits."""
    found = _ANSWER.search(request)
    assert found is not None
    return found.group(2)
