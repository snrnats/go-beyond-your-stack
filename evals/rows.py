"""What a run keeps of each graded answer: one row per (case, rep), and one error row per
attempt that gave nothing to score.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict

from go_beyond_your_stack.skill_checks.grading import CriterionOutcome

# What a labelled Criterion is: the grader's `not_assessed` is never a label.
type Label = Literal["met", "not_met"]
# `truncated`: the model's output was cut off at its token limit. `refused`: the provider
# declined to answer. Both are counted, and left out of the quality metrics.
type Status = Literal["ok", "truncated", "refused"]
# Why an attempt at a case gave nothing to score. None of them is the grader's judgement, so
# none is ever scored as a wrong answer.
type Failure = Literal["serving_error", "timeout", "model_mismatch", "harness_error"]


class _Record(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Usage(_Record):
    """The tokens of every model call a case made, as the provider counted them. As in
    pydantic-ai, `input_tokens` includes the cached ones.
    """

    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0


class CriterionRow(_Record):
    """One Criterion of a graded answer: its label, and what the grader made of it."""

    id: str
    expected: Label
    result: CriterionOutcome


class Row(_Record):
    """One graded answer of a run."""

    case_id: str
    rep: int
    question_id: str
    # The case's category first: what the report groups by.
    tags: tuple[str, ...]
    status: Status
    # The model that answered, as the provider named it in its response.
    model: str | None
    criteria: tuple[CriterionRow, ...]
    score: float
    expected_score: float
    # V11: how often the grader was asked again, and the Criteria the code overrode.
    retries: int
    overridden: tuple[str, ...]
    reasons: dict[str, str]
    usage: Usage
    # Seconds the provider took for the calls that answered, without waits and retries.
    model_seconds: float
    # Seconds the whole case took, with retries and their waits.
    wall_seconds: float
    # Model calls made, and how many of them failed.
    attempts: int
    failed_attempts: int


class ErrorRow(_Record):
    """One attempt at a case that gave nothing to score."""

    case_id: str
    rep: int
    failure: Failure
    detail: str
    model: str | None
    # What the attempt cost all the same.
    usage: Usage
    attempts: int
