from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field

from go_beyond_your_stack.schemas import CamelModel
from go_beyond_your_stack.skill_checks.skill_check import SkillCheckStatus


class SkillCheckStart(CamelModel):
    """Body of `POST /users/{userId}/skill-checks`: the increment to check."""

    skill: int
    level: int = Field(ge=1, le=4)


class MultipleChoiceQuestionView(CamelModel):
    """An MC question as the user sees it (V7). An option's index in `options` is its identity."""

    id: UUID
    kind: Literal["mc"]
    prompt: str
    options: list[str]


class ExplainBackQuestionView(CamelModel):
    """An EB question as the user sees it (V7)."""

    id: UUID
    kind: Literal["eb"]
    prompt: str


type QuestionView = Annotated[
    MultipleChoiceQuestionView | ExplainBackQuestionView, Field(discriminator="kind")
]


class SkillCheckSummaryView(CamelModel):
    """A Skill Check in the user's history."""

    id: UUID
    skill: int
    level: int
    status: SkillCheckStatus
    started_at: datetime


class SkillCheckView(SkillCheckSummaryView):
    """A Skill Check with its questions in the order served: the MC ones, then the EB ones."""

    questions: list[QuestionView]
