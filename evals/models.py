"""The models a run can grade with: a real one by its pydantic-ai name, or a stub.

The stubs answer from a case's labels, with no network. They prove the harness itself: a
grader that is always right must score 100%, and one that always says "met" must show up as
every wrong "met" there is to give.
"""

from collections.abc import Callable
from typing import cast

from pydantic_ai.exceptions import UserError
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models import Model, infer_model
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.settings import ModelSettings

from evals.datasets import GraderCase
from evals.rows import Label

# The model a case is graded on.
type ModelFor = Callable[[GraderCase], Model]

EFFORTS = ("low", "medium", "high", "xhigh", "max")
_STUB = "stub:"


class UnusableModelError(ValueError):
    """The model a run names can't be asked: an unknown name, or no API key for it."""


def model_for(name: str) -> ModelFor:
    """The model named `name` for every case: `stub:oracle`, `stub:always-met`,
    `stub:never-met`, or a pydantic-ai model name such as `anthropic:claude-opus-5-5`.

    Raises `UnusableModelError` before any case runs, where the service would find every call
    unavailable instead.
    """
    if name.startswith(_STUB):
        judge = _STUBS.get(name.removeprefix(_STUB))
        if judge is None:
            msg = f"{name} is not a stub: {', '.join(_STUB + stub for stub in _STUBS)}"
            raise UnusableModelError(msg)
        return lambda case: _stub(case, judge)
    try:
        model = infer_model(name)
    except (UserError, ValueError) as error:
        msg = f"The model {name!r} can't be used: {error}"
        raise UnusableModelError(msg) from error
    return lambda _case: model


def effort_settings(effort: str | None) -> ModelSettings | None:
    """The settings that ask an Anthropic model for `effort`; none leaves the model at its
    own default, as the service does.
    """
    if effort is None:
        return None
    return cast("ModelSettings", {"anthropic_effort": effort})


def _stub(case: GraderCase, judge: Callable[[Label], bool]) -> Model:
    """A model that finds a Criterion of `case` met when `judge` says so of its label. It
    quotes the whole answer as evidence, which is always found in it.
    """

    def respond(_messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        criteria = [
            {"id": criterion, "met": True, "evidence": case.answer}
            if judge(label)
            else {"id": criterion, "met": False, "reason": f"Your answer misses {criterion}."}
            for criterion, label in case.expected.items()
        ]
        return ModelResponse(
            parts=[ToolCallPart(info.output_tools[0].name, {"criteria": criteria})]
        )

    return FunctionModel(respond, model_name="stub")


_STUBS: dict[str, Callable[[Label], bool]] = {
    "oracle": lambda label: label == "met",
    "always-met": lambda _label: True,
    "never-met": lambda _label: False,
}
