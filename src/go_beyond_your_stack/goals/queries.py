from datetime import datetime
from operator import attrgetter
from typing import Literal
from uuid import UUID

from sqlalchemy import ColumnElement, select
from sqlalchemy.ext.asyncio import AsyncSession

from go_beyond_your_stack.goals.models import GoalAdjustmentRow, GoalRow, StepRow
from go_beyond_your_stack.goals.progress import days_since, next_run
from go_beyond_your_stack.goals.schemas import (
    AdjustmentView,
    CompletionView,
    GapSnapshot,
    GapView,
    GoalSummaryView,
    GoalTemplateView,
    GoalView,
    NextView,
    StepView,
    TargetSkillView,
    TopicView,
)
from go_beyond_your_stack.problems import ProblemError
from go_beyond_your_stack.skill_graph.graph import SkillGraph
from go_beyond_your_stack.skills.queries import current_verifications

# `{goalId}` in a path: a goal's id, or `current` for the user's active goal.
type GoalRef = UUID | Literal["current"]


def list_goal_templates(graph: SkillGraph) -> list[GoalTemplateView]:
    """The Goal Templates with their Target Profiles, in graph order."""
    return [
        GoalTemplateView(
            id=template.id,
            kind=template.kind,
            name=template.name,
            target=[TargetSkillView(skill=t.skill, level=t.level) for t in template.target_profile],
        )
        for template in graph.goal_templates
    ]


async def list_goals(session: AsyncSession, user_id: str) -> list[GoalSummaryView]:
    """The user's goals: the active one first, then the archived ones, newest first. Empty for a
    user id never seen."""
    rows = await session.execute(
        select(GoalRow.id, GoalRow.template_id, GoalRow.status, GoalRow.created_at)
        .where(GoalRow.user_id == user_id)
        .order_by(GoalRow.status == "archived", GoalRow.created_at.desc(), GoalRow.id)
    )
    return [GoalSummaryView.model_validate(row, from_attributes=True) for row in rows]


async def read_goal(
    session: AsyncSession, graph: SkillGraph, user_id: str, goal_ref: GoalRef
) -> GoalView:
    """One of the user's goals with its gap and path (§3, §4); archived goals too.

    Raises `404 not-found` for an unknown id, and `404 no-active-goal` for `current`.
    """
    goal_id = await session.scalar(select(GoalRow.id).where(*goal_filter(user_id, goal_ref)))
    if goal_id is None:
        raise goal_missing(goal_ref)
    return await goal_view(session, graph, goal_id)


async def read_next(
    session: AsyncSession,
    graph: SkillGraph,
    user_id: str,
    goal_ref: GoalRef,
    now: datetime,
    minutes: int | None = None,
) -> NextView:
    """The goal's next step(s) within the `minutes` budget (C7), its last completed step and the
    whole days since that completion (C8). Reading it never changes the path (AC4).

    Raises `404` like `read_goal`.
    """
    goal_id = await session.scalar(select(GoalRow.id).where(*goal_filter(user_id, goal_ref)))
    if goal_id is None:
        raise goal_missing(goal_ref)
    rows = await session.scalars(
        select(StepRow).where(StepRow.goal_id == goal_id).order_by(StepRow.position)
    )
    verified = await current_verifications(session, user_id)
    steps = [_step_view(graph, row, verified) for row in rows]
    todo = [step for step in steps if step.state == "todo"]
    run = next_run([step.minutes for step in todo], minutes)
    completed = [step for step in steps if step.completion]
    last = max(completed, key=attrgetter("completion.at"), default=None)
    return NextView(
        steps=todo[: run.length],
        over_budget=run.over_budget,
        last_completed=last,
        days_since_last_activity=(
            days_since(last.completion.at, now) if last and last.completion else None
        ),
    )


async def increment_in_path(session: AsyncSession, user_id: str, skill_id: int, level: int) -> bool:
    """Whether the user's current path has the increment `(skill_id, level)`: at least one step
    of it that isn't obsolete, whatever the states of its steps (V5).

    That is the path as `recalculate_path` keeps it: an increment with a `done` or `skipped`
    step keeps its place even when its remaining `todo` steps went obsolete. False for a user
    with no active goal.
    """
    step_id = await session.scalar(
        select(StepRow.id)
        .join(GoalRow, StepRow.goal_id == GoalRow.id)
        .where(
            *goal_filter(user_id, "current"),
            StepRow.skill_id == skill_id,
            StepRow.level == level,
            StepRow.state != "obsolete",
        )
        .limit(1)
    )
    return step_id is not None


def goal_filter(user_id: str, goal_ref: GoalRef) -> list[ColumnElement[bool]]:
    """Where-clauses that select the user's goal `goal_ref`."""
    if goal_ref == "current":
        return [GoalRow.user_id == user_id, GoalRow.status == "active"]
    return [GoalRow.user_id == user_id, GoalRow.id == goal_ref]


def goal_missing(goal_ref: GoalRef) -> ProblemError:
    if goal_ref == "current":
        return ProblemError(code="no-active-goal", detail="The user has no active goal")
    return ProblemError(code="not-found", detail=f"Goal {goal_ref} not found")


async def goal_view(session: AsyncSession, graph: SkillGraph, goal_id: UUID) -> GoalView:
    """The Goal view of an existing goal. Topic titles, summaries and minutes come from `graph`.

    A step whose Topic is no longer in the graph reads like a placeholder (`topic` null). Each
    step says whether its increment has a current Verification (§6, "Verification lifecycle").
    """
    goal = (
        await session.execute(
            select(
                GoalRow.id,
                GoalRow.user_id,
                GoalRow.template_id,
                GoalRow.status,
                GoalRow.revision,
                GoalRow.graph_version,
                GoalRow.gap,
            ).where(GoalRow.id == goal_id)
        )
    ).one()
    adjustments = await session.execute(
        select(
            GoalAdjustmentRow.skill_id.label("skill"),
            GoalAdjustmentRow.kind,
            GoalAdjustmentRow.level,
        )
        .where(GoalAdjustmentRow.goal_id == goal_id)
        .order_by(GoalAdjustmentRow.skill_id)
    )
    steps = await session.scalars(
        select(StepRow).where(StepRow.goal_id == goal_id).order_by(StepRow.position)
    )
    verified = await current_verifications(session, goal.user_id)
    snapshot = GapSnapshot.model_validate(goal.gap)
    return GoalView(
        id=goal.id,
        template_id=goal.template_id,
        status=goal.status,
        revision=goal.revision,
        graph_version=goal.graph_version,
        gap=GapView(
            items=snapshot.items,
            covered_skills=snapshot.covered_skills,
            adjustments=[
                AdjustmentView.model_validate(a, from_attributes=True) for a in adjustments
            ],
        ),
        steps=[_step_view(graph, step, verified) for step in steps],
    )


def _step_view(graph: SkillGraph, step: StepRow, verified: set[tuple[int, int]]) -> StepView:
    """`verified` holds the increments the user has a current Verification for."""
    topic = graph.topic(step.topic_id) if step.topic_id else None
    completion = (
        CompletionView(
            source=step.completion_source, at=step.completed_at, note=step.completion_note
        )
        if step.completion_source and step.completed_at
        else None
    )
    return StepView(
        id=step.id,
        skill=step.skill_id,
        level=step.level,
        topic=TopicView(id=topic.id, title=topic.title, summary=topic.summary) if topic else None,
        minutes=topic.minutes if topic else None,
        state=step.state,
        completion=completion,
        verified=(step.skill_id, step.level) in verified,
    )
