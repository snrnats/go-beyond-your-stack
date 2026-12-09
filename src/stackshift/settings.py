from decimal import Decimal
from pathlib import Path
from typing import Self

from pydantic import Field, model_validator
from pydantic_ai.profiles.anthropic import AnthropicEffort
from pydantic_settings import BaseSettings

_REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Service settings, read from environment variables (e.g. `SKILL_GRAPH_PATH`)."""

    skill_graph_path: Path = _REPO_ROOT / "docs" / "example-skill-graph.json"
    # The local database from `docker-compose.yml` (`make infra`).
    # pragma: allowlist nextline secret
    database_url: str = "postgresql+psycopg://stackshift:stackshift@localhost:5433/stackshift"
    # C9: recalculate active goals built from another graph version when the service starts.
    recalculate_outdated_goals_on_startup: bool = True

    # Skill checks (core-capabilities §6, "Settings"); they apply to every user.
    # Check length: how many MC and EB questions a skill check has.
    check_length_mc: int = Field(default=2, ge=0)
    check_length_eb: int = Field(default=3, ge=0)
    # Kind weights: the weight of each kind of question in the score (V13).
    kind_weight_mc: Decimal = Field(default=Decimal("1.0"), gt=0)
    kind_weight_eb: Decimal = Field(default=Decimal("1.5"), gt=0)
    # Pass mark: the score a skill check passes at, as a share of 1 (V14).
    pass_mark: Decimal = Field(default=Decimal("0.7"), ge=0, le=1)
    # V21: every LLM call fails at once, as if the provider were down.
    simulate_llm_outage: bool = False

    # Deployment of the LLM and the grading queue; not product behaviour.
    # The pydantic-ai name of the model behind every LLM call: it grades explain-back answers,
    # and drafts and validates the questions of `fill-question-bank`.
    llm_model: str = "anthropic:claude-opus-5-5"
    # The effort level of every LLM call, fixed so that changing the model doesn't silently
    # change how hard it thinks (V10). Models without effort levels ignore it.
    llm_effort: AnthropicEffort = "medium"
    # V18: seconds one LLM call may take in all, from the request to its last token; how often
    # a call that gets no response or runs out of time is made in all; and the seconds before
    # its first retry, doubled for each one after.
    llm_timeout_seconds: float = Field(default=60, gt=0)
    llm_attempts: int = Field(default=3, ge=1)
    llm_retry_delay_seconds: float = Field(default=1, ge=0)
    # V20: seconds before a pending skill check is graded again: the first wait, doubled after
    # each failed run, and the longest one.
    regrade_delay_seconds: float = Field(default=30, ge=0)
    regrade_delay_cap_seconds: float = Field(default=3600, ge=0)
    # Run the grading worker inside this process. Off, submits still queue their grading jobs,
    # which then wait: for a replica that should only serve requests while another one grades,
    # and for tests, which run the queued jobs by hand. Nothing else runs them.
    run_worker: bool = True
    # Where Arize Phoenix takes traces of every LLM call: by default the one `make infra` starts.
    # Empty, nothing is traced.
    phoenix_collector_endpoint: str = "http://localhost:6006"

    @model_validator(mode="after")
    def _a_skill_check_has_a_question(self) -> Self:
        if self.check_length_mc + self.check_length_eb == 0:
            msg = "The check length needs at least one question: check_length_mc + check_length_eb"
            raise ValueError(msg)
        return self
