"""Skill Entry rules (core-capabilities §2): checking and applying a bulk change. Pure functions."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from go_beyond_your_stack.problems import json_pointer
from go_beyond_your_stack.skill_graph.graph import SkillGraph

type Source = Literal["stated", "path"]


@dataclass(frozen=True)
class SkillEntry:
    """One skill in a user's profile: level 1-4, years >= 0, and who set it (P2)."""

    skill: int
    level: int
    years: int
    source: Source


@dataclass(frozen=True)
class SkillChange:
    """One item of a bulk change: set `skill` to `level`. Level 0 removes the entry (P3).

    `years` left out keeps the entry's current years, or is 0 for a new entry.
    """

    skill: int
    level: int
    years: int | None = None


def change_problems(changes: Sequence[SkillChange], graph: SkillGraph) -> list[dict[str, str]]:
    """Every problem in a bulk change, each with the JSON Pointer of the item it is about.

    A skill must be listed at most once, and be in the Skill Graph unless it is being removed
    (level 0), so a user can still remove a skill a later graph version dropped.
    """
    problems = []
    first_index: dict[int, int] = {}
    for index, change in enumerate(changes):
        pointer = json_pointer([index, "skill"])
        if change.level != 0 and graph.skill(change.skill) is None:
            problems.append({"detail": f"Unknown skill id {change.skill}", "pointer": pointer})
        first = first_index.setdefault(change.skill, index)
        if first != index:
            detail = f"Skill {change.skill} is already listed at {json_pointer([first])}"
            problems.append({"detail": detail, "pointer": pointer})
    return problems


def apply_changes(
    entries: Mapping[int, SkillEntry], changes: Sequence[SkillChange]
) -> dict[int, SkillEntry]:
    """The entries after a valid bulk change, by skill id.

    A listed skill is set, or removed at level 0; an unlisted skill is left as it is. Years
    left out keep the current years (0 for a new entry). Every entry set here is `stated`,
    even one that came from the path: the user's word wins.
    """
    updated = dict(entries)
    for change in changes:
        if change.level == 0:
            updated.pop(change.skill, None)
            continue
        years = change.years
        if years is None:
            current = updated.get(change.skill)
            years = current.years if current else 0
        updated[change.skill] = SkillEntry(change.skill, change.level, years, "stated")
    return updated
