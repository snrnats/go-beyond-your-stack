"""Learning Path (core-capabilities §4): Skill Increments, their Topics and their order. Pure.

`recalculation.recalculate_path` builds the steps from these rules.
"""

import heapq
from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass

from go_beyond_your_stack.goals.gap import GapItem
from go_beyond_your_stack.skill_graph.graph import SkillGraph, Topic


@dataclass(frozen=True, order=True)
class Increment:
    """A Skill Increment: raising `skill` from `level - 1` to `level`."""

    skill: int
    level: int


def skill_increments(items: Iterable[GapItem]) -> list[Increment]:
    """L1: one increment per level from `effectiveLevel + 1` up to `requiredLevel`."""
    return [
        Increment(item.skill, level)
        for item in items
        for level in range(item.effective_level + 1, item.required_level + 1)
    ]


def primary_skills(items: Iterable[GapItem]) -> frozenset[int]:
    """The skills a path puts first on a tie (L5 b): targets and additions."""
    return frozenset(item.skill for item in items if item.origin != "prerequisite")


def increment_topics(graph: SkillGraph, increment: Increment) -> tuple[Topic | None, ...]:
    """L2, L3: the increment's Topics in `order`, or one placeholder (None) when it has none."""
    return graph.topics_for(increment.skill, increment.level) or (None,)


def order_increments(
    increments: Collection[Increment], graph: SkillGraph, primary: Collection[int] = ()
) -> list[Increment]:
    """L4, L5: a topological order of the increments, the same for the same inputs.

    `(S, L)` comes after every lower level of S in the path, and after every `(R, ≤ minLevel)`
    in the path for each prerequisite R of S (L4). A skill whose prerequisite isn't in the path
    (known, or excluded) has nothing to wait for (G2). Among the increments ready at each point,
    the first is the one that (a) directly unblocks the most other increments (those that wait
    for it), then (b) whose skill is in `primary` (a target or an addition), then (c) by skill
    id and level (L5).
    """
    waits_for = _waits_for(increments, graph)
    unblocked_by: defaultdict[Increment, set[Increment]] = defaultdict(set)
    for increment, predecessors in waits_for.items():
        for predecessor in predecessors:
            unblocked_by[predecessor].add(increment)

    def priority(increment: Increment) -> tuple[int, bool, int, int]:
        return (
            -len(unblocked_by[increment]),
            increment.skill not in primary,
            increment.skill,
            increment.level,
        )

    remaining = {increment: len(predecessors) for increment, predecessors in waits_for.items()}
    ready = [(priority(i), i) for i, count in remaining.items() if count == 0]
    heapq.heapify(ready)
    ordered: list[Increment] = []
    while ready:
        _, increment = heapq.heappop(ready)
        ordered.append(increment)
        for successor in unblocked_by[increment]:
            remaining[successor] -= 1
            if remaining[successor] == 0:
                heapq.heappush(ready, (priority(successor), successor))
    return ordered


def _waits_for(
    increments: Collection[Increment], graph: SkillGraph
) -> dict[Increment, set[Increment]]:
    """The hard constraints of L4: for each increment, the increments that must come before it."""
    by_skill: defaultdict[int, list[Increment]] = defaultdict(list)
    for increment in set(increments):
        by_skill[increment.skill].append(increment)

    waits_for: dict[Increment, set[Increment]] = {}
    for skill, same_skill in by_skill.items():
        for increment in same_skill:
            waits_for[increment] = {i for i in same_skill if i.level < increment.level} | {
                i
                for p in graph.prerequisites_of(skill)
                for i in by_skill.get(p.requires, ())
                if i.level <= p.min_level
            }
    return waits_for
