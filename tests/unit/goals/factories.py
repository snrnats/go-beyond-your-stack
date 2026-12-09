"""Small factories for the goals unit tests: a Skill Graph from a few relations, gap items and
steps."""

from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from itertools import count
from uuid import UUID

from go_beyond_your_stack.goals.gap import AssumedLevel, GapItem, Origin
from go_beyond_your_stack.goals.steps import Completion, Step, StepState
from go_beyond_your_stack.skill_graph.graph import (
    Level,
    Prerequisite,
    Skill,
    SkillGraph,
    Strength,
    Topic,
    Transfer,
)

LEVELS = tuple(
    Level(n, name, f"{name} level") for n, name in enumerate(["None", "Bas", "Int", "Adv", "Exp"])
)
AT = datetime(2026, 12, 1, 9, 30, tzinfo=UTC)


def make_graph(
    skills: Iterable[int] = range(1, 10),
    prerequisites: Iterable[Prerequisite] = (),
    transfers: Iterable[Transfer] = (),
    topics: Iterable[Topic] = (),
) -> SkillGraph:
    return SkillGraph(
        version="test-1",
        levels=LEVELS,
        skills=tuple(Skill(s, f"Skill {s}") for s in skills),
        prerequisites=tuple(prerequisites),
        transfers=tuple(transfers),
        topics=tuple(topics),
    )


def prerequisite(skill: int, requires: int, min_level: int) -> Prerequisite:
    return Prerequisite(skill, requires, min_level)


def transfer(from_skill: int, to_skill: int, strength: Strength = "strong") -> Transfer:
    return Transfer(from_skill, to_skill, strength, f"{from_skill} carries over to {to_skill}")


def topic(topic_id: str, skill: int, level: int, order: int = 1) -> Topic:
    return Topic(topic_id, skill, level, order, title=topic_id.title(), minutes=20)


def item(
    skill: int,
    required: int,
    *,
    stated: int = 0,
    origin: Origin = "target",
    assumed: AssumedLevel | None = None,
) -> GapItem:
    return GapItem(skill, stated, assumed, required, origin)


def ids(start: int = 1) -> Callable[[], UUID]:
    """A predictable id source: UUID(int=start), UUID(int=start + 1), …"""
    numbers = count(start)
    return lambda: UUID(int=next(numbers))


def step(
    number: int,
    skill: int,
    level: int,
    topic_id: str | None = None,
    state: StepState = "todo",
) -> Step:
    """A step with id UUID(int=number); a `done` one gets a completion by the user."""
    completion = Completion("user", AT) if state == "done" else None
    return Step(UUID(int=number), skill, level, topic_id, state, completion)
