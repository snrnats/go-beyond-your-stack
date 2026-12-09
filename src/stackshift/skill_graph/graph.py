"""The Skill Graph: immutable in-memory data, loaded once at startup (core-capabilities §1)."""

from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import cached_property
from typing import Literal

type Strength = Literal["partial", "strong"]
type GoalKind = Literal["role", "project", "stack"]


@dataclass(frozen=True)
class Level:
    level: int
    name: str
    description: str


@dataclass(frozen=True)
class Skill:
    id: int
    name: str


@dataclass(frozen=True)
class Prerequisite:
    """Learning `skill` at any level needs `requires` at `min_level` or higher."""

    skill: int
    requires: int
    min_level: int
    reason: str | None = None


@dataclass(frozen=True)
class Transfer:
    """Knowing `from_skill` shortens learning `to_skill`. Direction matters."""

    from_skill: int
    to_skill: int
    strength: Strength
    reason: str


@dataclass(frozen=True)
class Resource:
    url: str
    title: str | None = None


@dataclass(frozen=True)
class Topic:
    """A Topic at `level` L teaches the step from L-1 to L."""

    id: str
    skill: int
    level: int
    order: int
    title: str
    minutes: int
    summary: str | None = None
    resources: tuple[Resource, ...] = ()


@dataclass(frozen=True)
class TargetSkill:
    """One entry of a Target Profile: a skill and the level the goal requires."""

    skill: int
    level: int


@dataclass(frozen=True)
class GoalTemplate:
    id: str
    kind: GoalKind
    name: str
    target_profile: tuple[TargetSkill, ...]


@dataclass(frozen=True)
class SkillGraph:
    version: str
    levels: tuple[Level, ...]
    skills: tuple[Skill, ...]
    prerequisites: tuple[Prerequisite, ...] = ()
    transfers: tuple[Transfer, ...] = ()
    goal_templates: tuple[GoalTemplate, ...] = ()
    topics: tuple[Topic, ...] = ()

    def skill(self, skill_id: int) -> Skill | None:
        return self._skills_by_id.get(skill_id)

    def prerequisites_of(self, skill_id: int) -> tuple[Prerequisite, ...]:
        return self._prerequisites_by_skill.get(skill_id, ())

    def transfers_into(self, skill_id: int) -> tuple[Transfer, ...]:
        return self._transfers_by_target.get(skill_id, ())

    def topics_for(self, skill_id: int, level: int) -> tuple[Topic, ...]:
        """The Topics of one Skill Increment, in Topic `order`."""
        return self._topics_by_increment.get((skill_id, level), ())

    def topic(self, topic_id: str) -> Topic | None:
        return self._topics_by_id.get(topic_id)

    def goal_template(self, template_id: str) -> GoalTemplate | None:
        return self._goal_templates_by_id.get(template_id)

    def level(self, level: int) -> Level:
        return self._levels_by_number[level]

    @cached_property
    def _skills_by_id(self) -> dict[int, Skill]:
        return {skill.id: skill for skill in self.skills}

    @cached_property
    def _topics_by_id(self) -> dict[str, Topic]:
        return {topic.id: topic for topic in self.topics}

    @cached_property
    def _goal_templates_by_id(self) -> dict[str, GoalTemplate]:
        return {template.id: template for template in self.goal_templates}

    @cached_property
    def _levels_by_number(self) -> dict[int, Level]:
        return {level.level: level for level in self.levels}

    @cached_property
    def _prerequisites_by_skill(self) -> dict[int, tuple[Prerequisite, ...]]:
        return _group(self.prerequisites, lambda p: p.skill)

    @cached_property
    def _transfers_by_target(self) -> dict[int, tuple[Transfer, ...]]:
        return _group(self.transfers, lambda t: t.to_skill)

    @cached_property
    def _topics_by_increment(self) -> dict[tuple[int, int], tuple[Topic, ...]]:
        ordered = sorted(self.topics, key=lambda t: t.order)
        return _group(ordered, lambda t: (t.skill, t.level))


def _group[K, V](items: Iterable[V], key: Callable[[V], K]) -> dict[K, tuple[V, ...]]:
    groups: defaultdict[K, list[V]] = defaultdict(list)
    for item in items:
        groups[key(item)].append(item)
    return {k: tuple(v) for k, v in groups.items()}
