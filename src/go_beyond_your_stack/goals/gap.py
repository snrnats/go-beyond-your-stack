"""Gap analysis (core-capabilities §3): from a Skill Profile and a Goal to Gap Items. Pure."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Literal

from go_beyond_your_stack.goals.goal_adjustments import GoalAdjustment
from go_beyond_your_stack.skill_graph.graph import SkillGraph, Strength, TargetSkill, Transfer

type Origin = Literal["target", "addition", "prerequisite"]

# A skill required in more than one way reports the first origin of this list.
_ORIGIN_PRECEDENCE: tuple[Origin, ...] = ("target", "addition", "prerequisite")
# The highest assumed level a transfer of each strength can give (step 2).
_TRANSFER_CAP: dict[Strength, int] = {"strong": 2, "partial": 1}
# A transfer counts only from a skill stated at this level or higher (step 2).
_TRANSFER_MIN_SOURCE_LEVEL = 2


@dataclass(frozen=True)
class AssumedLevel:
    """The level a Transfer credits in a skill, and the transfer that gives it (step 2)."""

    level: int
    transfer: Transfer


@dataclass(frozen=True)
class Requirement:
    """A required skill (step 1): its level, origin, and the required skills it is a
    prerequisite of."""

    skill: int
    level: int
    origin: Origin
    required_by: tuple[int, ...] = ()


@dataclass(frozen=True)
class GapItem:
    """A required skill whose Effective Level is below the required level (step 4).

    `assumed` is set only when a transfer credits more than the stated level.
    """

    skill: int
    stated_level: int
    assumed: AssumedLevel | None
    required_level: int
    origin: Origin
    required_by: tuple[int, ...] = ()

    @property
    def assumed_level(self) -> int:
        return self.assumed.level if self.assumed else 0

    @property
    def effective_level(self) -> int:
        """Effective Level = max(stated, assumed) (step 3)."""
        return max(self.stated_level, self.assumed_level)


@dataclass(frozen=True)
class CoveredSkill:
    """A required skill where a Transfer closes or shortens the gap."""

    skill: int
    assumed: AssumedLevel


@dataclass(frozen=True)
class Gap:
    items: tuple[GapItem, ...] = ()
    covered_skills: tuple[CoveredSkill, ...] = ()


def required_skills(
    graph: SkillGraph,
    target: Iterable[TargetSkill],
    adjustments: Iterable[GoalAdjustment],
    stated_levels: Mapping[int, int],
) -> dict[int, Requirement]:
    """Step 1, by skill id: the Target Profile and the Additions (G1), then their Prerequisites,
    followed down the graph. The highest level wins.

    Only a skill the user still has to learn (Effective Level below its required level) pulls
    in its prerequisites, so a skill the user knows, or a transfer covers, needs nothing more.
    An excluded skill is left out and pulls in no prerequisites, so excluding a target drops the
    prerequisite-only skills nothing else requires (G2). An adjustment for a skill the graph
    doesn't have has no effect (G4).
    """
    excluded = {a.skill for a in adjustments if a.kind == "exclusion"}
    levels: dict[int, int] = {}
    origins: dict[int, set[Origin]] = {}
    required_by: dict[int, set[int]] = {}
    to_learn: list[int] = []

    def require(skill: int, level: int, origin: Origin) -> None:
        was_to_learn = _to_learn(graph, skill, levels.get(skill, 0), stated_levels)
        levels[skill] = max(levels.get(skill, 0), level)
        origins.setdefault(skill, set()).add(origin)
        # Levels only rise, so a skill becomes one to learn at most once.
        if not was_to_learn and _to_learn(graph, skill, levels[skill], stated_levels):
            to_learn.append(skill)

    for t in target:
        require(t.skill, t.level, "target")
    for a in adjustments:
        if a.kind == "addition" and a.level is not None and graph.skill(a.skill) is not None:
            require(a.skill, a.level, "addition")

    while to_learn:
        skill = to_learn.pop()
        if skill in excluded:
            continue
        for p in graph.prerequisites_of(skill):
            if p.requires not in excluded:
                require(p.requires, p.min_level, "prerequisite")
                required_by.setdefault(p.requires, set()).add(skill)

    return {
        skill: Requirement(
            skill=skill,
            level=level,
            origin=next(o for o in _ORIGIN_PRECEDENCE if o in origins[skill]),
            required_by=tuple(sorted(required_by.get(skill, ()))),
        )
        for skill, level in sorted(levels.items())
        if skill not in excluded
    }


def assumed_level(
    graph: SkillGraph, skill: int, stated_levels: Mapping[int, int]
) -> AssumedLevel | None:
    """Step 2: the best level a Transfer into `skill` credits, from a skill *stated* at level 2
    or higher. `strong` gives min(level, 2), `partial` min(level, 1). Transfers never chain.
    Ties go to the lowest source skill id.
    """
    candidates = [
        AssumedLevel(min(stated_levels[t.from_skill], _TRANSFER_CAP[t.strength]), t)
        for t in graph.transfers_into(skill)
        if stated_levels.get(t.from_skill, 0) >= _TRANSFER_MIN_SOURCE_LEVEL
    ]
    return min(candidates, key=lambda c: (-c.level, c.transfer.from_skill), default=None)


def calculate_gap(
    graph: SkillGraph,
    target: Iterable[TargetSkill],
    adjustments: Iterable[GoalAdjustment],
    stated_levels: Mapping[int, int],
) -> Gap:
    """Steps 1-4: the Gap Items and the Covered Skills, each by skill id.

    A Covered Skill is a required skill below its required level where the assumed level is
    above the stated one: the transfer closes the gap, or shortens it. Only then does a Gap
    Item report the transfer.
    """
    items: list[GapItem] = []
    covered: list[CoveredSkill] = []
    for requirement in required_skills(graph, target, adjustments, stated_levels).values():
        stated = stated_levels.get(requirement.skill, 0)
        if stated >= requirement.level:
            continue
        assumed = _credit(graph, requirement.skill, stated_levels)
        if assumed:
            covered.append(CoveredSkill(requirement.skill, assumed))
        item = GapItem(
            skill=requirement.skill,
            stated_level=stated,
            assumed=assumed,
            required_level=requirement.level,
            origin=requirement.origin,
            required_by=requirement.required_by,
        )
        if item.effective_level < item.required_level:
            items.append(item)
    return Gap(tuple(items), tuple(covered))


def _credit(graph: SkillGraph, skill: int, stated_levels: Mapping[int, int]) -> AssumedLevel | None:
    """The assumed level, only when it is above the stated level."""
    assumed = assumed_level(graph, skill, stated_levels)
    if assumed and assumed.level > stated_levels.get(skill, 0):
        return assumed
    return None


def _to_learn(
    graph: SkillGraph, skill: int, required_level: int, stated_levels: Mapping[int, int]
) -> bool:
    """Whether the skill's Effective Level (step 3) is below `required_level`."""
    assumed = _credit(graph, skill, stated_levels)
    return max(stated_levels.get(skill, 0), assumed.level if assumed else 0) < required_level
