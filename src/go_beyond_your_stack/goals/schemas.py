from datetime import datetime
from uuid import UUID

from pydantic import Field

from go_beyond_your_stack.goals.gap import Origin
from go_beyond_your_stack.goals.goal_adjustments import AdjustmentKind
from go_beyond_your_stack.goals.models import GoalStatus
from go_beyond_your_stack.goals.steps import CompletionSource, StepState
from go_beyond_your_stack.schemas import CamelModel
from go_beyond_your_stack.skill_graph.graph import GoalKind, Strength


class TargetSkillView(CamelModel):
    skill: int
    level: int


class GoalTemplateView(CamelModel):
    id: str
    kind: GoalKind
    name: str
    target: list[TargetSkillView]


class GoalCreate(CamelModel):
    """Body of `POST /users/{userId}/goals`."""

    template_id: str


class StepCompletion(CamelModel):
    """Body of `POST …/steps/{stepId}/complete` (C1); the body itself is optional."""

    note: str | None = Field(default=None, max_length=500)


class AdjustmentChange(CamelModel):
    """Body of `PUT …/adjustments/{skillId}`: an addition needs a level, an exclusion takes none."""

    kind: AdjustmentKind
    level: int | None = Field(default=None, ge=1, le=4)


class TransferCreditView(CamelModel):
    """The Transfer that gives an assumed level, with the reason shown to the user."""

    from_skill: int = Field(alias="from")
    strength: Strength
    reason: str


class GapItemView(CamelModel):
    skill: int
    stated_level: int
    assumed_level: int
    transfer: TransferCreditView | None
    effective_level: int
    required_level: int
    origin: Origin
    required_by: list[int]


class CoveredSkillView(CamelModel):
    skill: int
    assumed_level: int
    transfer: TransferCreditView


class AdjustmentView(CamelModel):
    skill: int
    kind: AdjustmentKind
    level: int | None


class GapSnapshot(CamelModel):
    """The calculated part of a goal's gap, stored with each revision of its path."""

    items: list[GapItemView]
    covered_skills: list[CoveredSkillView]


class GapView(GapSnapshot):
    adjustments: list[AdjustmentView]


class TopicView(CamelModel):
    id: str
    title: str
    summary: str | None


class CompletionView(CamelModel):
    source: CompletionSource
    at: datetime
    note: str | None


class StepView(CamelModel):
    """A Step. `verified` says whether the user has a current Verification for its increment."""

    id: UUID
    skill: int
    level: int
    topic: TopicView | None
    minutes: int | None
    state: StepState
    completion: CompletionView | None
    verified: bool


class GoalView(CamelModel):
    id: UUID
    template_id: str
    status: GoalStatus
    revision: int
    graph_version: str
    gap: GapView
    steps: list[StepView]


class NextView(CamelModel):
    """`GET …/next`: the next step(s) (C7) and the returning user's last activity (C8)."""

    steps: list[StepView]
    over_budget: bool
    last_completed: StepView | None
    days_since_last_activity: int | None


class GoalSummaryView(CamelModel):
    id: UUID
    template_id: str
    status: GoalStatus
    created_at: datetime
