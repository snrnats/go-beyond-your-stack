"""The grader suite: one labelled answer through the service's own grader, to a row.

The grader is built as the service builds it (`make_grader`, with the service's effort and
limits), on a
metered model. So a change to its prompt, to the code's checks or to how the LLM is asked is
measured as it ships.
"""

import asyncio
import time
from dataclasses import dataclass

from pydantic_ai.profiles.anthropic import AnthropicEffort

from evals.datasets import GraderCase
from evals.metering import (
    Attempt,
    MeteredModel,
    answered,
    served_other_model,
    status_of,
    total_usage,
)
from evals.models import ModelFor
from evals.rows import CriterionRow, ErrorRow, Failure, Row
from go_beyond_your_stack.skill_checks.grader import make_grader
from go_beyond_your_stack.skill_checks.grading import CriterionResult, explain_back_score
from go_beyond_your_stack.skill_checks.llm import LlmUnavailableError


@dataclass(frozen=True)
class Limits:
    """How a case asks the LLM: the effort and limits of each call, the service's own unless a
    run asks for another effort (V10, V18), and the seconds the whole case may take. The
    service's timeout bounds each call; the ceiling bounds a case's calls and retries together.
    """

    effort: AnthropicEffort
    timeout: float
    attempts: int
    retry_delay: float
    ceiling: float


@dataclass(frozen=True)
class Graded:
    """What grading one case gave: a row to score, or an error to keep apart; and its trace."""

    outcome: Row | ErrorRow
    trace: list[dict[str, object]]


async def grade_case(
    case: GraderCase,
    rep: int,
    model_for: ModelFor,
    limits: Limits,
) -> Graded:
    """Grade `case` once, and say what came of it. Never raises for what the LLM did."""
    attempts: list[Attempt] = []
    model = model_for(case)
    grader = make_grader(
        MeteredModel(model, attempts),
        effort=limits.effort,
        timeout=limits.timeout,
        attempts=limits.attempts,
        retry_delay=limits.retry_delay,
    )
    question = case.question
    started = time.perf_counter()

    def failed(failure: Failure, detail: str) -> Graded:
        responses = answered(attempts)
        error = ErrorRow(
            case_id=case.id,
            rep=rep,
            failure=failure,
            detail=detail,
            model=responses[-1].served_model if responses else None,
            usage=total_usage(attempts),
            attempts=len(attempts),
        )
        return Graded(error, _trace(attempts))

    try:
        async with asyncio.timeout(limits.ceiling):
            grading = await grader(question.prompt, question.rubric, case.answer)
    except LlmUnavailableError as error:
        return failed("serving_error", str(error))
    except TimeoutError:
        return failed("timeout", f"The case took more than {limits.ceiling:g} seconds")
    wall_seconds = time.perf_counter() - started
    if other := served_other_model(model.model_name, attempts):
        return failed("model_mismatch", f"Asked {model.model_name}, answered by {other}")

    responses = answered(attempts)
    results = {criterion.id: criterion for criterion in grading.criteria}
    row = Row(
        case_id=case.id,
        rep=rep,
        question_id=question.id,
        tags=case.tags,
        status=status_of(attempts),
        model=responses[-1].served_model if responses else None,
        criteria=tuple(
            CriterionRow(id=criterion, expected=label, result=results[criterion].result)
            for criterion, label in case.expected.items()
        ),
        score=float(explain_back_score(question.rubric, grading.criteria)),
        expected_score=float(
            explain_back_score(
                question.rubric,
                (CriterionResult(id=key, result=label) for key, label in case.expected.items()),
            )
        ),
        retries=grading.retries,
        overridden=grading.overridden,
        reasons={
            criterion.id: criterion.reason for criterion in grading.criteria if criterion.reason
        },
        usage=total_usage(attempts),
        model_seconds=sum(attempt.seconds for attempt in responses),
        wall_seconds=wall_seconds,
        attempts=len(attempts),
        failed_attempts=len(attempts) - len(responses),
    )
    return Graded(row, _trace(attempts))


def _trace(attempts: list[Attempt]) -> list[dict[str, object]]:
    """Every call of a case as it was made: the messages sent, and the response or the error."""
    return [
        {"seconds": round(attempt.seconds, 3), "served_model": attempt.served_model}
        | attempt.exchange
        for attempt in attempts
    ]
