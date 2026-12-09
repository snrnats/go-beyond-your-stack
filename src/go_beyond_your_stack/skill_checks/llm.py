"""What every LLM edge of the slice shares: the grader, the generator and the solver.

How a call that gets no response is retried (V18), how a model is resolved for each call, the
one error for an LLM that can't be asked, and the model of a simulated outage (V21).
"""

from collections.abc import Sequence
from dataclasses import dataclass

import anyio
from pydantic_ai import Agent
from pydantic_ai.capabilities import TRANSIENT_MODEL_ERRORS, RetryOnModelErrors
from pydantic_ai.exceptions import (
    ModelAPIError,
    ModelRequestTimeout,
    ModelUnavailableError,
    UserError,
)
from pydantic_ai.messages import ModelMessage, ModelResponse
from pydantic_ai.models import Model, ModelRequestParameters, infer_model
from pydantic_ai.models.anthropic import AnthropicModelSettings
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.profiles.anthropic import AnthropicEffort
from pydantic_ai.settings import ModelSettings

# The longest wait before a call that got no response is tried again, in seconds (V18).
_MAX_RETRY_DELAY = 30.0


class LlmUnavailableError(Exception):
    """V18: the LLM gave nothing to go on for a call, after the retries allowed for it."""


class _Deadline(WrapperModel):
    """V18: a model whose every call ends after `timeout` seconds, from the request to its last
    token, with `ModelRequestTimeout`, an error that is retried.

    pydantic-ai's own `request_timeout` is one deadline for a call and all its retries, and the
    client's `timeout` bounds only each chunk of a streamed response.
    """

    def __init__(self, wrapped: Model, timeout: float) -> None:
        super().__init__(wrapped)
        self.timeout = timeout

    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        try:
            with anyio.fail_after(self.timeout):
                return await super().request(messages, model_settings, model_request_parameters)
        except TimeoutError as error:
            raise ModelRequestTimeout(self.model_name, self.timeout) from error


@dataclass(frozen=True)
class Llm:
    """A model as one edge asks it: `model` is a pydantic-ai model or the name of one.

    Each call to it runs at `effort` (V10) and gets `timeout` seconds in all, from the request
    to its last token. A call that gets no response, an error or a timeout, is made up to
    `attempts` times, after waits that start at `retry_delay` seconds and double, with jitter
    (V18). No sampling setting is sent: current models reject them.
    """

    model: Model | str
    effort: AnthropicEffort
    timeout: float
    attempts: int
    retry_delay: float

    async def ask[Deps, Output](
        self, agent: Agent[Deps, Output], prompt: str, *, deps: Deps
    ) -> Output:
        """The output of one run of `agent` on the model.

        A model's name is resolved at each call, so a model that can't be used yet, for want
        of an API key, is an unavailable LLM and not a failed start. Raises
        `LlmUnavailableError` then, and when the model gives no response (V18). Output the
        agent can't use is the caller's to handle: pydantic-ai's `UnexpectedModelBehavior`
        passes through.
        """
        try:
            model = infer_model(self.model)
        except UserError as error:
            msg = f"The model {self.model!r} can't be used: {error}"
            raise LlmUnavailableError(msg) from error
        no_response_retries = RetryOnModelErrors(
            # A call that runs out of time is retried like one that gets no response (V18).
            retry_on=(*TRANSIENT_MODEL_ERRORS, ModelRequestTimeout),
            max_attempts=self.attempts,
            initial_delay=self.retry_delay,
            max_delay=max(self.retry_delay, _MAX_RETRY_DELAY),
        )
        try:
            result = await agent.run(
                prompt,
                model=_Deadline(model, self.timeout),
                deps=deps,
                model_settings=AnthropicModelSettings(
                    # The client's own limit, which `_Deadline` holds each call to in all.
                    timeout=self.timeout,
                    # Ignored by models that aren't Anthropic's.
                    anthropic_effort=self.effort,
                ),
                capabilities=[no_response_retries],
            )
        except ModelAPIError as error:
            msg = f"{type(error).__name__}: {error}"
            raise LlmUnavailableError(msg) from error
        return result.output


def outage_model() -> Model:
    """V21: a model whose every call fails at once, as if the provider were down."""

    def down(_messages: Sequence[ModelMessage], _info: AgentInfo) -> ModelResponse:
        raise ModelUnavailableError(model_name, "Simulated LLM outage")

    model_name = "simulated-outage"
    return FunctionModel(down, model_name=model_name)
