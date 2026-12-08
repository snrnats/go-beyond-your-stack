import pytest

from go_beyond_your_stack.skills.skill_entries import (
    SkillChange,
    SkillEntry,
    apply_changes,
    change_problems,
)

# The tiny graph (tests/conftest.py) has skills 1, 2 and 3.


def stated(skill: int, level: int, years: int = 0) -> SkillEntry:
    return SkillEntry(skill, level, years, "stated")


def from_path(skill: int, level: int, years: int = 0) -> SkillEntry:
    return SkillEntry(skill, level, years, "path")


@pytest.mark.parametrize(
    ("changes", "problems"),
    [
        pytest.param([SkillChange(1, 3), SkillChange(2, 0)], [], id="valid"),
        pytest.param(
            [SkillChange(1, 3), SkillChange(99, 1)],
            [{"detail": "Unknown skill id 99", "pointer": "/1/skill"}],
            id="unknown skill",
        ),
        pytest.param(
            [SkillChange(1, 3), SkillChange(2, 1), SkillChange(1, 0)],
            [{"detail": "Skill 1 is already listed at /0", "pointer": "/2/skill"}],
            id="same skill twice",
        ),
        pytest.param(
            [SkillChange(98, 1), SkillChange(2, 1), SkillChange(2, 2), SkillChange(97, 1)],
            [
                {"detail": "Unknown skill id 98", "pointer": "/0/skill"},
                {"detail": "Skill 2 is already listed at /1", "pointer": "/2/skill"},
                {"detail": "Unknown skill id 97", "pointer": "/3/skill"},
            ],
            id="every problem is listed",
        ),
        pytest.param(
            [SkillChange(99, 0)], [], id="level 0 removes a skill the graph no longer has"
        ),
        pytest.param(
            [SkillChange(99, 1), SkillChange(99, 2)],
            [
                {"detail": "Unknown skill id 99", "pointer": "/0/skill"},
                {"detail": "Unknown skill id 99", "pointer": "/1/skill"},
                {"detail": "Skill 99 is already listed at /0", "pointer": "/1/skill"},
            ],
            id="unknown and repeated",
        ),
    ],
)
def test_change_problems(skill_graph, changes, problems):
    assert change_problems(changes, skill_graph) == problems


@pytest.mark.parametrize(
    ("entries", "changes", "expected"),
    [
        pytest.param(
            [],
            [SkillChange(1, 3, 5), SkillChange(2, 1, 4)],
            [stated(1, 3, 5), stated(2, 1, 4)],
            id="adds entries; years with level 1 is fine",
        ),
        pytest.param(
            [stated(1, 2, 1)], [SkillChange(1, 4, 6)], [stated(1, 4, 6)], id="updates an entry"
        ),
        pytest.param(
            [stated(1, 2), stated(2, 1)],
            [SkillChange(1, 0, 3)],
            [stated(2, 1)],
            id="level 0 removes",
        ),
        pytest.param([], [SkillChange(1, 0)], [], id="level 0 on a missing entry is a no-op"),
        pytest.param(
            [stated(1, 2, 7)], [SkillChange(1, 3)], [stated(1, 3, 7)], id="no years keeps them"
        ),
        pytest.param(
            [from_path(2, 2, 3)],
            [SkillChange(2, 3)],
            [stated(2, 3, 3)],
            id="no years keeps them on a path entry",
        ),
        pytest.param([], [SkillChange(1, 2)], [stated(1, 2, 0)], id="no years on a new entry"),
        pytest.param(
            [stated(1, 2, 7)], [SkillChange(1, 2, 0)], [stated(1, 2, 0)], id="years 0 is set"
        ),
        pytest.param([], [], [], id="no changes"),
        pytest.param(
            [stated(1, 2), from_path(2, 2)],
            [SkillChange(3, 1)],
            [stated(1, 2), from_path(2, 2), stated(3, 1)],
            id="unlisted skills are untouched",
        ),
        pytest.param(
            [from_path(2, 3)], [SkillChange(2, 2)], [stated(2, 2)], id="lowering a path level"
        ),
        pytest.param(
            [from_path(2, 3)], [SkillChange(2, 3)], [stated(2, 3)], id="the user's word wins"
        ),
    ],
)
def test_apply_changes(entries, changes, expected):
    current = {entry.skill: entry for entry in entries}

    assert apply_changes(current, changes) == {entry.skill: entry for entry in expected}


def test_apply_changes_leaves_the_current_entries_alone():
    current = {1: stated(1, 2)}

    apply_changes(current, [SkillChange(1, 0)])

    assert current == {1: stated(1, 2)}
