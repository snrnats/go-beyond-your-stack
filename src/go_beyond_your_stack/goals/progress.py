"""Progress check (core-capabilities §5): finished increments, C5 and what comes next. Pure."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from go_beyond_your_stack.goals.path import Increment, increment_topics
from go_beyond_your_stack.goals.steps import FINISHED_STATES, Step
from go_beyond_your_stack.skill_graph.graph import SkillGraph


def is_finished(graph: SkillGraph, increment: Increment, steps: Iterable[Step]) -> bool:
    """C4: an increment is finished when every Topic the graph lists for it (or its
    placeholder, L3) has a `done` or `skipped` step among `steps`. Obsolete steps never count.
    """
    finished = {
        step.topic
        for step in steps
        if Increment(step.skill, step.level) == increment and step.state in FINISHED_STATES
    }
    return all(
        (topic.id if topic else None) in finished for topic in increment_topics(graph, increment)
    )


def raised_level(
    graph: SkillGraph, increment: Increment, steps: Iterable[Step], level: int
) -> int | None:
    """C4: the level a finished increment raises its skill to (`source: path`), or None when
    the increment isn't finished or the skill's `level` is already as high. Undoing a step
    never lowers it (C3).
    """
    if increment.level > level and is_finished(graph, increment, steps):
        return increment.level
    return None


def gap_changes_beyond(
    increment: Increment, needed_before: Iterable[Increment], needed_after: Iterable[Increment]
) -> bool:
    """C5: whether a C4 raise of `increment`'s skill changes the gap beyond that increment,
    comparing the increments the gap needs (L1) before and after it.
    """
    return set(needed_before) - {increment} != set(needed_after) - {increment}


@dataclass(frozen=True)
class NextRun:
    """C7: how many of the `todo` steps, in path order, come next, and whether the first one
    doesn't fit the budget."""

    length: int
    over_budget: bool


def next_run(minutes: Sequence[int | None], budget: int | None = None) -> NextRun:
    """C7: the next steps, from the minutes of every `todo` step in path order (None for a
    placeholder, which has no estimate).

    Without a budget, only the first step. With one, the longest run from the first step whose
    minutes add up to no more than the budget; a placeholder ends the run. It always has at
    least one step: a first step that doesn't fit, or has no estimate, comes alone and
    `over_budget`.
    """
    if not minutes:
        return NextRun(0, over_budget=False)
    if budget is None:
        return NextRun(1, over_budget=False)
    length, total = 0, 0
    for estimate in minutes:
        if estimate is None or total + estimate > budget:
            break
        length, total = length + 1, total + estimate
    if length == 0:
        return NextRun(1, over_budget=True)
    return NextRun(length, over_budget=False)


def days_since(at: datetime, now: datetime) -> int:
    """C8: calendar days in UTC from `at` to `now` (23:00 to 08:00 the next day is 1), never
    below 0."""
    return max((now.astimezone(UTC).date() - at.astimezone(UTC).date()).days, 0)
