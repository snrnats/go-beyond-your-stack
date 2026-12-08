"""Transaction scripts for goals: each takes the user lock first (architecture decision 3)."""

import logging
from collections.abc import Sequence
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import ColumnElement, delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from go_beyond_your_stack.goals.gap import Gap, calculate_gap
from go_beyond_your_stack.goals.goal_adjustments import GoalAdjustment, adjustment_problems
from go_beyond_your_stack.goals.models import GoalAdjustmentRow, GoalRow, StepRow
from go_beyond_your_stack.goals.path import Increment, skill_increments
from go_beyond_your_stack.goals.progress import gap_changes_beyond, raised_level
from go_beyond_your_stack.goals.queries import GoalRef, goal_filter, goal_missing, goal_view
from go_beyond_your_stack.goals.recalculation import build_new_path, recalculate_path
from go_beyond_your_stack.goals.schemas import (
    CoveredSkillView,
    GapItemView,
    GapSnapshot,
    GoalView,
    TransferCreditView,
)
from go_beyond_your_stack.goals.steps import (
    Completion,
    Step,
    StepAction,
    StepRefusedError,
    change_step,
    complete_by_check,
)
from go_beyond_your_stack.problems import ProblemError, validation_failed
from go_beyond_your_stack.skill_graph.graph import SkillGraph, Transfer
from go_beyond_your_stack.skills.path_levels import raise_level_from_path
from go_beyond_your_stack.skills.queries import skill_levels
from go_beyond_your_stack.users.commands import lock_user

logger = logging.getLogger(__name__)


async def set_goal(
    session: AsyncSession,
    graph: SkillGraph,
    user_id: str,
    template_id: str,
    now: datetime,
) -> GoalView:
    """Make a goal from a Goal Template the user's active goal, and build its path (P4, C12).

    The current active goal is archived with its adjustments and path. The new path is built
    to a fixed point first (`build_new_path`): the Skill Entries its finished increments raise
    are saved with it (C4, assumption 5), and it is always revision 1. An unknown template
    raises `422 validation-failed` and saves nothing.
    """
    template = graph.goal_template(template_id)
    if template is None:
        detail = f"Unknown goal template id {template_id!r}"
        raise validation_failed([{"detail": detail, "pointer": "/templateId"}])
    async with session.begin():
        await lock_user(session, user_id)
        await session.execute(
            update(GoalRow)
            .where(GoalRow.user_id == user_id, GoalRow.status == "active")
            .values(status="archived")
        )
        new_path = build_new_path(
            graph,
            template.target_profile,
            await skill_levels(session, user_id),
            uuid4,
            await _earlier_completions(session, user_id),
        )
        for skill_id, level in new_path.raised_levels.items():
            await raise_level_from_path(session, user_id, skill_id, level)
        goal = GoalRow(
            id=uuid4(),
            user_id=user_id,
            template_id=template_id,
            status="active",
            revision=1,
            graph_version=graph.version,
            gap=_gap_snapshot(new_path.gap).model_dump(mode="json"),
            created_at=now,
        )
        session.add(goal)
        session.add_all(_step_row(goal.id, n, step) for n, step in enumerate(new_path.steps))
        return await goal_view(session, graph, goal.id)


async def set_adjustment(
    session: AsyncSession,
    graph: SkillGraph,
    user_id: str,
    goal_ref: GoalRef,
    adjustment: GoalAdjustment,
) -> GoalView:
    """Set the goal's adjustment for a skill, replacing any it has (G1, G2, G5), and
    recalculate the path (C9).

    Raises `422 validation-failed` for an invalid adjustment, `404` for a missing goal and
    `409 goal-archived` for an archived one; nothing is saved then.
    """
    if problems := adjustment_problems(adjustment, graph):
        raise validation_failed(problems)
    async with session.begin():
        await lock_user(session, user_id)
        goal = await _writable_goal(session, user_id, goal_ref)
        upsert = insert(GoalAdjustmentRow).values(
            goal_id=goal.id, skill_id=adjustment.skill, kind=adjustment.kind, level=adjustment.level
        )
        await session.execute(
            upsert.on_conflict_do_update(
                index_elements=[GoalAdjustmentRow.goal_id, GoalAdjustmentRow.skill_id],
                set_={"kind": upsert.excluded.kind, "level": upsert.excluded.level},
            )
        )
        await _recalculate(session, graph, goal)
        return await goal_view(session, graph, goal.id)


async def delete_adjustment(
    session: AsyncSession,
    graph: SkillGraph,
    user_id: str,
    goal_ref: GoalRef,
    skill_id: int,
) -> GoalView:
    """Delete the goal's adjustment for a skill (G5) and recalculate the path (C9).

    Raises `404 not-found` when the skill has no adjustment, besides the errors of a missing or
    archived goal.
    """
    async with session.begin():
        await lock_user(session, user_id)
        goal = await _writable_goal(session, user_id, goal_ref)
        deleted = await session.scalar(
            delete(GoalAdjustmentRow)
            .where(GoalAdjustmentRow.goal_id == goal.id, GoalAdjustmentRow.skill_id == skill_id)
            .returning(GoalAdjustmentRow.skill_id)
        )
        if deleted is None:
            detail = f"Goal {goal.id} has no adjustment for skill {skill_id}"
            raise ProblemError(code="not-found", detail=detail)
        await _recalculate(session, graph, goal)
        return await goal_view(session, graph, goal.id)


async def complete_step(
    session: AsyncSession,
    graph: SkillGraph,
    user_id: str,
    goal_ref: GoalRef,
    step_id: UUID,
    now: datetime,
    note: str | None = None,
) -> GoalView:
    """C1: mark a `todo` step done by the user, with an optional note; then C4 and C5."""
    return await _change_step(session, graph, user_id, goal_ref, step_id, "complete", now, note)


async def skip_step(
    session: AsyncSession,
    graph: SkillGraph,
    user_id: str,
    goal_ref: GoalRef,
    step_id: UUID,
    now: datetime,
) -> GoalView:
    """C2: skip a `todo` step within the increment's skip limit; then C4 and C5."""
    return await _change_step(session, graph, user_id, goal_ref, step_id, "skip", now)


async def reopen_step(
    session: AsyncSession,
    graph: SkillGraph,
    user_id: str,
    goal_ref: GoalRef,
    step_id: UUID,
    now: datetime,
) -> GoalView:
    """C3: move a `done` or `skipped` step back to `todo`; then C4 and C5."""
    return await _change_step(session, graph, user_id, goal_ref, step_id, "reopen", now)


async def recalculate_active_goal(session: AsyncSession, graph: SkillGraph, user_id: str) -> None:
    """Recalculate the user's active goal, if any, inside the caller's transaction (C9, C10).

    For writes of other slices that change the gap, such as a changed Skill Entry (P5). The
    caller must already hold the user lock.
    """
    goal = await session.scalar(select(GoalRow).where(*goal_filter(user_id, "current")))
    if goal is not None:
        await _recalculate(session, graph, goal)


async def complete_increment_by_check(
    session: AsyncSession,
    graph: SkillGraph,
    user_id: str,
    skill_id: int,
    level: int,
    now: datetime,
) -> None:
    """V16: mark the `todo` steps of the increment `(skill_id, level)` in the user's active goal
    `done` by a passed Skill Check; then C4 and C5. `skipped` steps stay skipped.

    Nothing changes when the increment has no `todo` step any more: it became obsolete, was
    finished, or the user has no active goal. For the skill checks slice, inside its
    transaction: the caller must already hold the user lock.
    """
    goal = await session.scalar(select(GoalRow).where(*goal_filter(user_id, "current")))
    if goal is None:
        return
    increment = Increment(skill_id, level)
    rows = [
        row
        for row in await _step_rows(session, goal.id)
        if Increment(row.skill_id, row.level) == increment
    ]
    if not any(row.state == "todo" for row in rows):
        return
    after = []
    for row in rows:
        step = _step(row)
        if step.state == "todo":
            step = complete_by_check(step, now)
            _save_step(row, step)
        after.append(step)
    await _raise_skill_entry(session, graph, goal, increment, after)


async def recalculate_outdated_goals(
    sessions: async_sessionmaker[AsyncSession], graph: SkillGraph
) -> int:
    """Recalculate every active goal built from another graph version (C9), one transaction
    per user under the user lock. A user whose recalculation fails is logged and skipped.
    Returns how many goals were recalculated.
    """
    async with sessions() as session:
        user_ids = list(await session.scalars(select(GoalRow.user_id).where(*_outdated(graph))))
    recalculated = 0
    for user_id in user_ids:
        try:
            async with sessions.begin() as session:
                await lock_user(session, user_id)
                # Another start, or a new goal, may have got there first.
                goal = await session.scalar(
                    select(GoalRow).where(GoalRow.user_id == user_id, *_outdated(graph))
                )
                if goal is not None:
                    await _recalculate(session, graph, goal)
                    recalculated += 1
        except Exception:
            logger.exception("Recalculating the active goal of user %s failed", user_id)
    return recalculated


def _outdated(graph: SkillGraph) -> list[ColumnElement[bool]]:
    return [GoalRow.status == "active", GoalRow.graph_version != graph.version]


async def _writable_goal(session: AsyncSession, user_id: str, goal_ref: GoalRef) -> GoalRow:
    """The user's goal `goal_ref`; raises `404` when missing and `409` when archived."""
    goal = await session.scalar(select(GoalRow).where(*goal_filter(user_id, goal_ref)))
    if goal is None:
        raise goal_missing(goal_ref)
    if goal.status == "archived":
        raise ProblemError(code="goal-archived", detail=f"Goal {goal.id} is archived")
    return goal


async def _change_step(
    session: AsyncSession,
    graph: SkillGraph,
    user_id: str,
    goal_ref: GoalRef,
    step_id: UUID,
    action: StepAction,
    now: datetime,
    note: str | None = None,
) -> GoalView:
    """Change one step of a writable goal (C1-C3); a step that finishes its increment raises the
    Skill Entry (C4). Reopening never changes the entry (C3).

    A raise refreshes the goal's gap, and recalculates the path only when the gap changes
    beyond the increment (C5). Raises `404 not-found` for a step not in the goal, and `409` for
    a change the step rules refuse; nothing is saved then.
    """
    async with session.begin():
        await lock_user(session, user_id)
        goal = await _writable_goal(session, user_id, goal_ref)
        rows = await _step_rows(session, goal.id)
        row = next((row for row in rows if row.id == step_id), None)
        if row is None:
            detail = f"Step {step_id} not found in goal {goal.id}"
            raise ProblemError(code="not-found", detail=detail)
        increment = Increment(row.skill_id, row.level)
        increment_steps = [_step(r) for r in rows if Increment(r.skill_id, r.level) == increment]
        try:
            changed = change_step(_step(row), action, increment_steps, now, note)
        except StepRefusedError as error:
            raise ProblemError(code=error.code, detail=error.detail) from error
        _save_step(row, changed)
        after = [changed if step.id == changed.id else step for step in increment_steps]
        await _raise_skill_entry(session, graph, goal, increment, after)
        return await goal_view(session, graph, goal.id)


async def _raise_skill_entry(
    session: AsyncSession,
    graph: SkillGraph,
    goal: GoalRow,
    increment: Increment,
    increment_steps: Sequence[Step],
) -> None:
    """C4: raise the Skill Entry when the increment is finished and that raises it, and refresh
    the goal's gap. The path is recalculated only when the gap changes beyond the increment (C5).
    """
    current = (await skill_levels(session, goal.user_id)).get(increment.skill, 0)
    level = raised_level(graph, increment, increment_steps, current)
    if level is None:
        return
    gap_before = await _calculate_gap(session, graph, goal)
    await raise_level_from_path(session, goal.user_id, increment.skill, level)
    gap_after = await _calculate_gap(session, graph, goal)
    if gap_changes_beyond(
        increment, skill_increments(gap_before.items), skill_increments(gap_after.items)
    ):
        await _recalculate(session, graph, goal)
    else:
        goal.gap = _gap_snapshot(gap_after).model_dump(mode="json")


async def _recalculate(session: AsyncSession, graph: SkillGraph, goal: GoalRow) -> None:
    """A new revision of the goal's path (C10)."""
    goal.revision += 1
    await _build_path(session, graph, goal)


async def _step_rows(session: AsyncSession, goal_id: UUID) -> list[StepRow]:
    """The goal's steps in order: the path, then the obsolete steps."""
    rows = await session.scalars(
        select(StepRow).where(StepRow.goal_id == goal_id).order_by(StepRow.position)
    )
    return list(rows)


async def _calculate_gap(session: AsyncSession, graph: SkillGraph, goal: GoalRow) -> Gap:
    """The goal's gap from its template, adjustments and the user's current Skill Profile."""
    template = graph.goal_template(goal.template_id)
    adjustments = await session.scalars(
        select(GoalAdjustmentRow).where(GoalAdjustmentRow.goal_id == goal.id)
    )
    return calculate_gap(
        graph,
        template.target_profile if template else (),
        [GoalAdjustment(a.skill_id, a.kind, a.level) for a in adjustments],
        await skill_levels(session, goal.user_id),
    )


async def _build_path(session: AsyncSession, graph: SkillGraph, goal: GoalRow) -> None:
    """Calculate the gap, rebuild the path from the current steps and save both, with the graph
    version they were built from.
    """
    gap = await _calculate_gap(session, graph, goal)
    rows = {row.id: row for row in await _step_rows(session, goal.id)}
    steps = recalculate_path([_step(row) for row in rows.values()], gap.items, graph, uuid4)
    for position, step in enumerate(steps):
        if row := rows.get(step.id):
            row.position = position
            row.state = step.state
        else:
            session.add(_step_row(goal.id, position, step))
    goal.gap = _gap_snapshot(gap).model_dump(mode="json")
    goal.graph_version = graph.version


async def _earlier_completions(session: AsyncSession, user_id: str) -> dict[str, Completion]:
    """The latest completion of each Topic the user completed under an archived goal (C12)."""
    rows = await session.scalars(
        select(StepRow)
        .join(GoalRow, StepRow.goal_id == GoalRow.id)
        .where(
            GoalRow.user_id == user_id,
            GoalRow.status == "archived",
            StepRow.state == "done",
            StepRow.topic_id.is_not(None),
        )
        .order_by(StepRow.completed_at)
    )
    return {
        row.topic_id: completion
        for row in rows
        if row.topic_id and (completion := _completion(row))
    }


def _completion(row: StepRow) -> Completion | None:
    if row.completion_source and row.completed_at:
        return Completion(row.completion_source, row.completed_at, row.completion_note)
    return None


def _step(row: StepRow) -> Step:
    return Step(row.id, row.skill_id, row.level, row.topic_id, row.state, _completion(row))


def _save_step(row: StepRow, step: Step) -> None:
    """Copy a changed step's state and completion to its row."""
    completion = step.completion
    row.state = step.state
    row.completion_source = completion.source if completion else None
    row.completed_at = completion.at if completion else None
    row.completion_note = completion.note if completion else None


def _step_row(goal_id: UUID, position: int, step: Step) -> StepRow:
    completion = step.completion
    return StepRow(
        id=step.id,
        goal_id=goal_id,
        position=position,
        skill_id=step.skill,
        level=step.level,
        topic_id=step.topic,
        state=step.state,
        completion_source=completion.source if completion else None,
        completed_at=completion.at if completion else None,
        completion_note=completion.note if completion else None,
    )


def _gap_snapshot(gap: Gap) -> GapSnapshot:
    return GapSnapshot(
        items=[
            GapItemView(
                skill=item.skill,
                stated_level=item.stated_level,
                assumed_level=item.assumed_level,
                transfer=_transfer_view(item.assumed.transfer) if item.assumed else None,
                effective_level=item.effective_level,
                required_level=item.required_level,
                origin=item.origin,
                required_by=list(item.required_by),
            )
            for item in gap.items
        ],
        covered_skills=[
            CoveredSkillView(
                skill=covered.skill,
                assumed_level=covered.assumed.level,
                transfer=_transfer_view(covered.assumed.transfer),
            )
            for covered in gap.covered_skills
        ],
    )


def _transfer_view(transfer: Transfer) -> TransferCreditView:
    return TransferCreditView(
        from_skill=transfer.from_skill, strength=transfer.strength, reason=transfer.reason
    )
