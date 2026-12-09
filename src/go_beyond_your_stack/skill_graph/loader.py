"""Read and validate the Skill Graph file (core-capabilities §1).

The service refuses to start on an invalid graph: every problem found is listed in one error.
Checks run in two passes. Shape (types, ranges, allowed values) is checked by pydantic first;
when the shape is valid, integrity (unique ids, known references, no prerequisite cycle) is
checked next.
"""

import json
from collections import Counter
from collections.abc import Hashable, Sequence
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pydantic.alias_generators import to_camel

from go_beyond_your_stack.skill_graph.graph import (
    GoalKind,
    GoalTemplate,
    Level,
    Prerequisite,
    Resource,
    Skill,
    SkillGraph,
    Strength,
    TargetSkill,
    Topic,
    Transfer,
)

LEVEL_NUMBERS = range(5)

type _SkillLevel = Annotated[int, Field(ge=1, le=4)]


class SkillGraphError(Exception):
    """The Skill Graph file is unreadable or invalid."""

    def __init__(self, source: str, problems: list[str]) -> None:
        self.problems = problems
        listed = "\n".join(f"  - {problem}" for problem in problems)
        super().__init__(f"Invalid skill graph {source}:\n{listed}")


class _FileModel(BaseModel):
    # Fields named "_" are labels for humans; pydantic ignores unknown fields.
    model_config = ConfigDict(alias_generator=to_camel, frozen=True)


class _Level(_FileModel):
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)


class _Node(_FileModel):
    id: int
    name: str = Field(min_length=1)


class _Prerequisite(_FileModel):
    skill: int
    requires: int
    min_level: _SkillLevel
    reason: str | None = None


class _Transfer(_FileModel):
    from_skill: int = Field(alias="from")
    to_skill: int = Field(alias="to")
    strength: Strength
    reason: str = Field(min_length=1)


class _TargetSkill(_FileModel):
    skill: int
    level: _SkillLevel


class _GoalTemplate(_FileModel):
    id: str = Field(min_length=1)
    kind: GoalKind
    name: str = Field(min_length=1)
    target: tuple[_TargetSkill, ...] = Field(min_length=1)


class _Resource(_FileModel):
    url: str
    title: str | None = None


class _Topic(_FileModel):
    id: str = Field(min_length=1)
    skill: int
    level: _SkillLevel
    order: int
    title: str = Field(min_length=1)
    minutes: int = Field(ge=15, le=25)
    summary: str | None = None
    resources: tuple[_Resource, ...] = ()


class _GraphFile(_FileModel):
    version: str = Field(min_length=1)
    levels: dict[int, _Level]
    nodes: tuple[_Node, ...]
    prerequisites: tuple[_Prerequisite, ...] = ()
    transfers: tuple[_Transfer, ...] = ()
    goal_templates: tuple[_GoalTemplate, ...]
    topics: tuple[_Topic, ...]


def load_skill_graph(path: Path) -> SkillGraph:
    """Read the graph file at `path`; raise `SkillGraphError` listing every problem."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise SkillGraphError(str(path), [f"cannot read the file: {error}"]) from error
    return parse_skill_graph(data, source=str(path))


def parse_skill_graph(data: object, source: str = "<data>") -> SkillGraph:
    """Validate decoded JSON and build the graph; raise `SkillGraphError` listing every problem."""
    try:
        graph_file = _GraphFile.model_validate(data)
    except ValidationError as error:
        raise SkillGraphError(source, _shape_problems(error)) from error
    if problems := _integrity_problems(graph_file):
        raise SkillGraphError(source, problems)
    return _to_graph(graph_file)


def _integrity_problems(graph_file: _GraphFile) -> list[str]:
    """Cross-record rules: levels 0-4, no duplicates, known skill references, prerequisite DAG."""
    problems: list[str] = []
    if sorted(graph_file.levels) != list(LEVEL_NUMBERS):
        problems.append(f"levels: must name exactly the levels {list(LEVEL_NUMBERS)}")
    problems += _duplicates("nodes", "id", [node.id for node in graph_file.nodes])
    problems += _duplicates("goalTemplates", "id", [t.id for t in graph_file.goal_templates])
    problems += _duplicates("topics", "id", [topic.id for topic in graph_file.topics])
    problems += _duplicates(
        "prerequisites",
        "(skill, requires)",
        [(p.skill, p.requires) for p in graph_file.prerequisites],
    )
    problems += _duplicates(
        "transfers", "(from, to)", [(t.from_skill, t.to_skill) for t in graph_file.transfers]
    )
    problems += _duplicates(
        "topics",
        "(skill, level, order)",
        [(topic.skill, topic.level, topic.order) for topic in graph_file.topics],
    )
    for i, template in enumerate(graph_file.goal_templates):
        problems += _duplicates(
            f"goalTemplates[{i}].target", "skill", [target.skill for target in template.target]
        )
    problems += [
        f"transfers[{i}]: transfer from a skill to itself"
        for i, t in enumerate(graph_file.transfers)
        if t.from_skill == t.to_skill
    ]

    skill_ids = {node.id for node in graph_file.nodes}
    references = [
        *(
            (f"prerequisites[{i}].{field}", skill_id)
            for i, p in enumerate(graph_file.prerequisites)
            for field, skill_id in (("skill", p.skill), ("requires", p.requires))
        ),
        *(
            (f"transfers[{i}].{field}", skill_id)
            for i, t in enumerate(graph_file.transfers)
            for field, skill_id in (("from", t.from_skill), ("to", t.to_skill))
        ),
        *(
            (f"goalTemplates[{i}].target[{j}].skill", target.skill)
            for i, template in enumerate(graph_file.goal_templates)
            for j, target in enumerate(template.target)
        ),
        *((f"topics[{i}].skill", topic.skill) for i, topic in enumerate(graph_file.topics)),
    ]
    problems += [
        f"{where}: unknown skill id {skill_id}"
        for where, skill_id in references
        if skill_id not in skill_ids
    ]

    if cycle := _prerequisite_cycle(graph_file.prerequisites):
        problems.append(f"prerequisites: cycle (skill -> requires) {' -> '.join(map(str, cycle))}")
    return problems


def _duplicates(where: str, what: str, values: Sequence[Hashable]) -> list[str]:
    return [f"{where}: duplicate {what} {value!r}" for value, n in Counter(values).items() if n > 1]


def _prerequisite_cycle(prerequisites: tuple[_Prerequisite, ...]) -> list[int] | None:
    requires: dict[int, set[int]] = {}
    for p in prerequisites:
        requires.setdefault(p.skill, set()).add(p.requires)
    try:
        TopologicalSorter(requires).prepare()
    except CycleError as error:
        return list(reversed(error.args[1]))
    return None


def _shape_problems(error: ValidationError) -> list[str]:
    return [
        f"{_location(e['loc'])}: {e['msg']} (got {e['input']!r})"
        if e["type"] != "missing"
        else f"{_location(e['loc'])}: {e['msg']}"
        for e in error.errors()
    ]


def _location(loc: tuple[int | str, ...]) -> str:
    text = ""
    for part in loc:
        text += f"[{part}]" if isinstance(part, int) else f".{part}"
    return text.removeprefix(".") or "<root>"


def _to_graph(graph_file: _GraphFile) -> SkillGraph:
    return SkillGraph(
        version=graph_file.version,
        levels=tuple(
            Level(number, level.name, level.description)
            for number, level in sorted(graph_file.levels.items())
        ),
        skills=tuple(Skill(node.id, node.name) for node in graph_file.nodes),
        prerequisites=tuple(
            Prerequisite(p.skill, p.requires, p.min_level, p.reason)
            for p in graph_file.prerequisites
        ),
        transfers=tuple(
            Transfer(t.from_skill, t.to_skill, t.strength, t.reason) for t in graph_file.transfers
        ),
        goal_templates=tuple(
            GoalTemplate(
                id=template.id,
                kind=template.kind,
                name=template.name,
                target_profile=tuple(TargetSkill(t.skill, t.level) for t in template.target),
            )
            for template in graph_file.goal_templates
        ),
        topics=tuple(
            Topic(
                id=topic.id,
                skill=topic.skill,
                level=topic.level,
                order=topic.order,
                title=topic.title,
                minutes=topic.minutes,
                summary=topic.summary,
                resources=tuple(Resource(r.url, r.title) for r in topic.resources),
            )
            for topic in graph_file.topics
        ),
    )
