"""A scripted model that stands in for every LLM call of a Question Bank fill: the two
generators, the solver and the grader. A pydantic-ai `FunctionModel`, as in `grader_models.py`.
"""

from collections.abc import Callable, Sequence

from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from go_beyond_your_stack.skill_checks.generator import (
    EXPLAIN_BACK_INSTRUCTIONS,
    MULTIPLE_CHOICE_INSTRUCTIONS,
    SOLVER_INSTRUCTIONS,
)
from tests.grader_models import judging, met, not_met, requested
from tests.question_bank import RIGHT, STRONG


def options_in(request: str) -> list[str]:
    """The option texts a solver request lists, in its order."""
    lines = request.split("\nOptions:\n")[1].splitlines()
    return [line.split(": ", 1)[1] for line in lines]


def right_option(request: str) -> int:
    """Solves a `multiple_choice_draft`: the index its right option has in the request."""
    return options_in(request).index(RIGHT)


def by_reference(criterion: str, answer: str) -> dict:
    """Judges the reference answers of an `explain_back_draft` as V3 hopes: every Criterion
    met by the strong one, none by the weak one.
    """
    if answer == STRONG:
        return met(criterion, answer)
    return not_met(criterion, f"Your answer misses {criterion}.")


def filling(
    mc: Sequence[dict] = (),
    eb: Sequence[dict] = (),
    *,
    solve: Callable[[str], int] = right_option,
    judge: Callable[[str, str], dict] = by_reference,
) -> tuple[FunctionModel, list[str]]:
    """A model that fills the bank, and the role of each call it got, in turn: "mc" or "eb"
    for a generator, "solver" or "grader".

    The generators write the drafts `mc` and `eb`, however many are asked for. The solver
    answers with `solve(request)`, and the grader judges with `judge(criterion id, answer)`.
    """
    calls: list[str] = []
    grader = judging(judge)
    roles = {
        MULTIPLE_CHOICE_INSTRUCTIONS.strip(): "mc",
        EXPLAIN_BACK_INSTRUCTIONS.strip(): "eb",
        SOLVER_INSTRUCTIONS.strip(): "solver",
    }

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        role = roles.get(info.instructions or "", "grader")
        calls.append(role)
        if role == "grader":
            assert grader.function is not None
            response = grader.function(messages, info)
            assert isinstance(response, ModelResponse)
            return response
        if role == "solver":
            output: dict = {"option": solve(requested(messages))}
        else:
            output = {"questions": list(mc if role == "mc" else eb)}
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, output)])

    return FunctionModel(respond), calls
