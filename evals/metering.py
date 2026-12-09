"""Metering: what each model call of a case took, read where the service can't see it.

`Llm.ask` returns only an agent's output. A `MeteredModel` wraps the model a case runs on and
records every call the agent makes to it: the retries of a call that got no response (V18) and
the grader's second call (V11) included.
"""

import re
import time
from dataclasses import dataclass, field
from typing import Any

from pydantic_ai.messages import ModelMessage, ModelMessagesTypeAdapter, ModelResponse
from pydantic_ai.models import Model, ModelRequestParameters
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.settings import ModelSettings, merge_model_settings

from evals.rows import Status, Usage


@dataclass(frozen=True)
class Attempt:
    """One call to the model: what it took, and what was said, for the case's trace."""

    seconds: float
    # None for a call that failed: it got no response.
    served_model: str | None = None
    finish_reason: str | None = None
    usage: Usage = field(default_factory=Usage)
    error: str | None = None
    exchange: dict[str, Any] = field(default_factory=dict)


class MeteredModel(WrapperModel):
    """A model that records each call made to it in `attempts`, and asks the wrapped model
    with `extra_settings` on top of its own: a variant's effort level, say. Settings given
    with a run still win, so the service's timeout is the one that applies.
    """

    def __init__(
        self,
        wrapped: Model,
        attempts: list[Attempt],
        extra_settings: ModelSettings | None = None,
    ) -> None:
        super().__init__(wrapped)
        self.attempts = attempts
        self.extra_settings = extra_settings

    @property
    def settings(self) -> ModelSettings | None:
        return merge_model_settings(self.wrapped.settings, self.extra_settings)

    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        asked = ModelMessagesTypeAdapter.dump_python(messages, mode="json")
        started = time.perf_counter()
        try:
            response = await super().request(messages, model_settings, model_request_parameters)
        except Exception as error:
            self.attempts.append(
                Attempt(
                    seconds=time.perf_counter() - started,
                    error=f"{type(error).__name__}: {error}",
                    exchange={"messages": asked, "error": f"{type(error).__name__}: {error}"},
                )
            )
            raise
        # The provider's own measure of the call when it gives one: it leaves out the wait
        # for a free slot.
        seconds = (
            response.duration.total_seconds()
            if response.duration is not None
            else time.perf_counter() - started
        )
        self.attempts.append(
            Attempt(
                seconds=seconds,
                served_model=response.model_name,
                finish_reason=response.finish_reason,
                usage=Usage(
                    input_tokens=response.usage.input_tokens,
                    output_tokens=response.usage.output_tokens,
                    cache_read_tokens=response.usage.cache_read_tokens,
                    cache_write_tokens=response.usage.cache_write_tokens,
                ),
                exchange={
                    "messages": asked,
                    "response": ModelMessagesTypeAdapter.dump_python([response], mode="json")[0],
                },
            )
        )
        return response


def answered(attempts: list[Attempt]) -> list[Attempt]:
    """The calls that got a response."""
    return [attempt for attempt in attempts if attempt.error is None]


def total_usage(attempts: list[Attempt]) -> Usage:
    """The tokens of every call of a case."""
    return Usage(
        input_tokens=sum(attempt.usage.input_tokens for attempt in attempts),
        output_tokens=sum(attempt.usage.output_tokens for attempt in attempts),
        cache_read_tokens=sum(attempt.usage.cache_read_tokens for attempt in attempts),
        cache_write_tokens=sum(attempt.usage.cache_write_tokens for attempt in attempts),
    )


def status_of(attempts: list[Attempt]) -> Status:
    """What the model's last response says of a case: whether it was cut off, or refused.

    Read from the response, because the grader folds both into "unusable output", which looks
    like a grading the model got wrong.
    """
    responses = answered(attempts)
    reason = responses[-1].finish_reason if responses else None
    if reason == "length":
        return "truncated"
    if reason == "content_filter":
        return "refused"
    return "ok"


def served_other_model(requested: str, attempts: list[Attempt]) -> str | None:
    """The name of a model that answered a call in place of the `requested` one, if any.

    A provider may answer under a dated name of the model asked for; any other name means
    the numbers would be another model's.
    """
    dated = re.compile(re.escape(requested) + r"-\d{8}")
    for attempt in answered(attempts):
        served = attempt.served_model
        if served is not None and served != requested and not dated.fullmatch(served):
            return served
    return None
