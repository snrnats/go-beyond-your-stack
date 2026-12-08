"""What every LLM edge of the slice shares: the grader, the generator and the solver.

How a call that gets no response is retried (V18), how a model is resolved for each call, the
one error for an LLM that can't be asked, and the model of a simulated outage (V21).
"""

from collections.abc import Sequence
from dataclasses import dataclass

from pydantic_ai import Agent
from pydantic_ai.capabilities import RetryOnModelErrors
from pydantic_ai.exceptions import ModelAPIError, ModelUnavailableError, UserError
from pydantic_ai.messages import ModelMessage, ModelResponse
from pydantic_ai.models import Model, infer_model
from pydantic_ai.models.function import AgentInfo, FunctionModel

# The longest wait before a call that got no response is tried again, in seconds (V18).
_MAX_RETRY_DELAY = 30.0


class LlmUnavailableError(Exception):
    """V18: the LLM gave nothing to go on for a call, after the retries allowed for it."""


@dataclass(frozen=True)
class Llm:
    """A model as one edge asks it: `model` is a pydantic-ai model or the name of one.

    Each call to it gets `timeout` seconds. A call that gets no response, an error or a
    timeout, is made up to `attempts` times, after waits that start at `retry_delay` seconds
    and double, with jitter (V18).
    """

    model: Model | str
    timeout: float
    attempts: int
    retry_delay: float

    async def ask[Deps, Output](
        self, agent: Agent[Deps, Output], prompt: str, *, deps: Deps, deterministic: bool = False
    ) -> Output:
        """The output of one run of `agent` on the model; `deterministic` asks for sampling as
        deterministic as the model allows, which some models ignore.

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
            max_attempts=self.attempts,
            initial_delay=self.retry_delay,
            max_delay=max(self.retry_delay, _MAX_RETRY_DELAY),
        )
        try:
            result = await agent.run(
                prompt,
                model=model,
                deps=deps,
                model_settings={"timeout": self.timeout, "temperature": 0}
                if deterministic
                else {"timeout": self.timeout},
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
