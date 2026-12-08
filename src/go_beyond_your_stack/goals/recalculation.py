"""Recalculating a Learning Path (core-capabilities §5, C10, C12). Pure.

Building a new path is a recalculation of a path with no steps yet.
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from go_beyond_your_stack.goals.gap import Gap, GapItem, calculate_gap
from go_beyond_your_stack.goals.path import (
    Increment,
    increment_topics,
    order_increments,
    primary_skills,
    skill_increments,
)
from go_beyond_your_stack.goals.progress import raised_level
from go_beyond_your_stack.goals.steps import FINISHED_STATES, Completion, Step, make_obsolete
from go_beyond_your_stack.skill_graph.graph import SkillGraph, TargetSkill


@dataclass(frozen=True)
class NewPath:
    """A new goal's gap and steps, and the levels its finished increments raise (C4)."""

    gap: Gap
    steps: list[Step]
    raised_levels: dict[int, int]


def build_new_path(
    graph: SkillGraph,
    target: Iterable[TargetSkill],
    stated_levels: Mapping[int, int],
    new_id: Callable[[], UUID],
    earlier_completions: Mapping[str, Completion],
) -> NewPath:
    """The gap and path of a new goal, built to a fixed point (C12, C4, assumption 5).

    A step whose Topic the user completed under an archived goal starts `done` (C12). An
    increment whose steps all start done raises its skill to the increment's level (C4), which
    can change the gap (C5): then the gap and path are built again from the raised levels,
    until nothing more is raised. So a new path has no obsolete steps.
    """
    target = tuple(target)
    raised: dict[int, int] = {}
    while True:
        levels = {**stated_levels, **raised}
        gap = calculate_gap(graph, target, (), levels)
        steps = recalculate_path([], gap.items, graph, new_id, earlier_completions)
        more = {
            increment.skill: level
            for increment in sorted({Increment(s.skill, s.level) for s in steps})
            if (level := raised_level(graph, increment, steps, levels.get(increment.skill, 0)))
        }
        if not more:
            return NewPath(gap, steps, raised)
        raised |= more


def recalculate_path(
    steps: Sequence[Step],
    items: Sequence[GapItem],
    graph: SkillGraph,
    new_id: Callable[[], UUID],
    earlier_completions: Mapping[str, Completion] | None = None,
) -> list[Step]:
    """The goal's steps after a recalculation: the path in order, then the obsolete steps.

    `steps` are the current steps in the same order. The path's increments are the ones the gap
    needs (L1) plus every increment that still has `done` or `skipped` steps, so finished work
    keeps its place in the order, which follows L4 and L5 (C10).

    - A needed increment gets one step per Topic, or a placeholder (L2, L3). A step it already
      has for that Topic (or placeholder) keeps its id and state; any other one is created as
      `todo`, or as `done` with the completion copied when the user completed its Topic under an
      archived goal (`earlier_completions`, by Topic id; C12).
    - `done` and `skipped` steps are never removed or changed (C10). The ones the increment no
      longer plans stay after its planned steps.
    - Every other `todo` step becomes `obsolete` (C10). Obsolete is terminal: an obsolete step
      is never reused, and its increment gets a new step if it is needed again.
    - Obsolete steps follow the path: the ones that were already obsolete, then the new ones,
      each in their previous order.
    """
    earlier_completions = earlier_completions or {}
    current = [step for step in steps if step.state != "obsolete"]
    needed = set(skill_increments(items))
    kept = {Increment(s.skill, s.level) for s in current if s.state in FINISHED_STATES}

    by_increment: dict[Increment, list[Step]] = {}
    for step in current:
        by_increment.setdefault(Increment(step.skill, step.level), []).append(step)

    path: list[Step] = []
    for increment in order_increments(needed | kept, graph, primary_skills(items)):
        existing = by_increment.pop(increment, [])
        by_topic: dict[str | None, Step] = {}
        for step in existing:
            by_topic.setdefault(step.topic, step)
        planned = [
            by_topic.pop(topic_id, None)
            or _new_step(increment, topic_id, new_id, earlier_completions)
            for topic_id in _planned_topic_ids(graph, increment, needed)
        ]
        planned_ids = {step.id for step in planned}
        path += planned
        path += [s for s in existing if s.id not in planned_ids and s.state in FINISHED_STATES]

    in_path = {step.id for step in path}
    newly_obsolete = [make_obsolete(s) for s in current if s.id not in in_path]
    already_obsolete = [step for step in steps if step.state == "obsolete"]
    return [*path, *already_obsolete, *newly_obsolete]


def _planned_topic_ids(
    graph: SkillGraph, increment: Increment, needed: set[Increment]
) -> list[str | None]:
    """The Topic ids of a needed increment's steps (None for a placeholder); none otherwise."""
    if increment not in needed:
        return []
    return [topic.id if topic else None for topic in increment_topics(graph, increment)]


def _new_step(
    increment: Increment,
    topic_id: str | None,
    new_id: Callable[[], UUID],
    earlier_completions: Mapping[str, Completion],
) -> Step:
    completion = earlier_completions.get(topic_id) if topic_id else None
    return Step(
        id=new_id(),
        skill=increment.skill,
        level=increment.level,
        topic=topic_id,
        state="done" if completion else "todo",
        completion=completion,
    )
