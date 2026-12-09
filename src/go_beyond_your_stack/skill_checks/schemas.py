from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field

from go_beyond_your_stack.schemas import CamelModel
from go_beyond_your_stack.skill_checks.answers import MAX_ANSWER_LENGTH, OPTIONS
from go_beyond_your_stack.skill_checks.grading import CriterionOutcome, Verdict
from go_beyond_your_stack.skill_checks.skill_check import SkillCheckStatus


class SkillCheckStart(CamelModel):
    """Body of `POST /users/{userId}/skill-checks`: the increment to check."""

    skill: int
    level: int = Field(ge=1, le=4)


class AnswerSubmission(CamelModel):
    """One answer of a submit: the index of the chosen `option` for a multiple-choice
    question, or the `text` for an explain-back one.
    """

    question: UUID
    option: int | None = Field(default=None, ge=OPTIONS[0], le=OPTIONS[-1])
    text: str | None = Field(default=None, max_length=MAX_ANSWER_LENGTH)


class SkillCheckSubmission(CamelModel):
    """Body of `POST …/skill-checks/{checkId}/submit`. A question left out is unanswered."""

    answers: list[AnswerSubmission]


class MultipleChoiceResultView(CamelModel):
    """The result of an MC question (V15): the option the user chose (null when unanswered),
    the correct one, and the misconception the chosen option stands for when it was wrong.
    """

    chosen: int | None
    correct: int
    misconception: str | None


class CriterionResultView(CamelModel):
    """One Criterion of a graded explain-back answer (V15).

    `evidence` is the passage of the user's own answer that shows a `met` Criterion. `reason`
    says what the answer misses on a `not_met` one, and is the only text the LLM wrote; it is
    null for an answer too short to grade (V12). A `not_assessed` Criterion has neither (V11).
    """

    id: str
    text: str
    points: int
    result: CriterionOutcome
    evidence: str | None
    reason: str | None


class ExplainBackResultView(CamelModel):
    """The result of an EB question (V15): the user's answer (null when unanswered), and its
    Criteria once the answer is graded.
    """

    answer: str | None
    criteria: list[CriterionResultView] | None


class MultipleChoiceQuestionView(CamelModel):
    """An MC question as the user sees it (V7). An option's index in `options` is its identity.

    `result` is null until the answers are submitted.
    """

    id: UUID
    kind: Literal["mc"]
    prompt: str
    options: list[str]
    result: MultipleChoiceResultView | None


class ExplainBackQuestionView(CamelModel):
    """An EB question as the user sees it (V7). `result` is null until the answers are
    submitted.
    """

    id: UUID
    kind: Literal["eb"]
    prompt: str
    result: ExplainBackResultView | None


type QuestionView = Annotated[
    MultipleChoiceQuestionView | ExplainBackQuestionView, Field(discriminator="kind")
]


class OptionView(CamelModel):
    """An option of a banked MC question, with its key: `misconception` is what a wrong option
    stands for, and null on the correct one.
    """

    text: str
    correct: bool
    misconception: str | None


class CriterionView(CamelModel):
    """A Criterion of the Rubric of a banked EB question."""

    id: str
    text: str
    points: int


class BankedMultipleChoiceView(CamelModel):
    """An MC question of the Question Bank as an operator sees it: with its key. An option's
    index in `options` is its identity.
    """

    id: UUID
    skill: int
    level: int
    kind: Literal["mc"]
    prompt: str
    created_at: datetime
    options: list[OptionView]


class BankedExplainBackView(CamelModel):
    """An EB question of the Question Bank as an operator sees it: with its Rubric."""

    id: UUID
    skill: int
    level: int
    kind: Literal["eb"]
    prompt: str
    created_at: datetime
    criteria: list[CriterionView]


type BankedQuestionView = Annotated[
    BankedMultipleChoiceView | BankedExplainBackView, Field(discriminator="kind")
]


class QuestionCountView(CamelModel):
    """How many questions of each kind the Question Bank holds for one increment (V4)."""

    skill: int
    level: int
    mc: int
    eb: int


class SkillCheckSummaryView(CamelModel):
    """A Skill Check in the user's history. `score`, from 0 to 1, and `verdict` are null until
    it is `graded`.
    """

    id: UUID
    skill: int
    level: int
    status: SkillCheckStatus
    started_at: datetime
    score: float | None
    verdict: Verdict | None


class SkillCheckView(SkillCheckSummaryView):
    """A Skill Check with its questions in the order served: the MC ones, then the EB ones."""

    questions: list[QuestionView]
