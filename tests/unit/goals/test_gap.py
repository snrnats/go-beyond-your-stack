from dataclasses import replace

import pytest

from go_beyond_your_stack.goals.gap import (
    AssumedLevel,
    CoveredSkill,
    Gap,
    Requirement,
    assumed_level,
    calculate_gap,
    required_skills,
)
from go_beyond_your_stack.goals.goal_adjustments import GoalAdjustment
from go_beyond_your_stack.skill_graph.graph import TargetSkill
from tests.unit.goals.factories import item, make_graph, prerequisite, transfer

# 3 needs 2 at level 2, 2 needs 1 at level 1; 4 needs 1 at level 3.
CHAIN = make_graph(
    prerequisites=[prerequisite(3, 2, 2), prerequisite(2, 1, 1), prerequisite(4, 1, 3)]
)


def addition(skill: int, level: int) -> GoalAdjustment:
    return GoalAdjustment(skill, "addition", level)


def exclusion(skill: int) -> GoalAdjustment:
    return GoalAdjustment(skill, "exclusion")


def target(*pairs: tuple[int, int]) -> list[TargetSkill]:
    return [TargetSkill(skill, level) for skill, level in pairs]


@pytest.mark.parametrize(
    ("goal", "adjustments", "expected"),
    [
        pytest.param(
            target((3, 3)),
            [],
            [
                Requirement(1, 1, "prerequisite", (2,)),
                Requirement(2, 2, "prerequisite", (3,)),
                Requirement(3, 3, "target"),
            ],
            id="prerequisites are followed down the graph",
        ),
        pytest.param(
            target((3, 3), (4, 1)),
            [],
            [
                Requirement(1, 3, "prerequisite", (2, 4)),
                Requirement(2, 2, "prerequisite", (3,)),
                Requirement(3, 3, "target"),
                Requirement(4, 1, "target"),
            ],
            id="the highest level wins",
        ),
        pytest.param(
            target((3, 3), (2, 1)),
            [],
            [
                Requirement(1, 1, "prerequisite", (2,)),
                Requirement(2, 2, "target", (3,)),
                Requirement(3, 3, "target"),
            ],
            id="a target that is also a prerequisite is a target",
        ),
        pytest.param(
            target((4, 2)),
            [addition(2, 3)],
            [
                Requirement(1, 3, "prerequisite", (2, 4)),
                Requirement(2, 3, "addition"),
                Requirement(4, 2, "target"),
            ],
            id="an addition pulls in its prerequisites (G1)",
        ),
        pytest.param(
            target((2, 1)),
            [addition(2, 4)],
            [Requirement(1, 1, "prerequisite", (2,)), Requirement(2, 4, "target")],
            id="an addition above a target raises it; the origin stays target",
        ),
        pytest.param(
            target((3, 3), (4, 1)),
            [exclusion(3)],
            [Requirement(1, 3, "prerequisite", (4,)), Requirement(4, 1, "target")],
            id="excluding a target drops its prerequisite-only skills (G2)",
        ),
        pytest.param(
            target((3, 3)),
            [exclusion(2)],
            [Requirement(3, 3, "target")],
            id="an excluded prerequisite pulls in nothing",
        ),
        pytest.param(
            target((2, 1)),
            [exclusion(7), addition(99, 2), exclusion(99)],
            [Requirement(1, 1, "prerequisite", (2,)), Requirement(2, 1, "target")],
            id="adjustments that match nothing have no effect (G4)",
        ),
    ],
)
def test_required_skills(goal, adjustments, expected):
    assert list(required_skills(CHAIN, goal, adjustments, {}).values()) == expected


@pytest.mark.parametrize(
    ("goal", "stated", "expected"),
    [
        pytest.param(
            target((2, 3)),
            {2: 4},
            [Requirement(2, 3, "target")],
            id="a skill the user knows pulls in no prerequisites",
        ),
        pytest.param(
            target((3, 3)),
            {2: 2},
            [Requirement(2, 2, "prerequisite", (3,)), Requirement(3, 3, "target")],
            id="a prerequisite the user meets pulls in nothing further",
        ),
        pytest.param(
            target((2, 1), (3, 3)),
            {2: 1},
            [
                Requirement(1, 1, "prerequisite", (2,)),
                Requirement(2, 2, "target", (3,)),
                Requirement(3, 3, "target"),
            ],
            id="a skill met at first pulls in prerequisites once required higher",
        ),
    ],
)
def test_only_skills_to_learn_pull_in_prerequisites(goal, stated, expected):
    assert list(required_skills(CHAIN, goal, [], stated).values()) == expected


def test_a_skill_a_transfer_covers_pulls_in_no_prerequisites():
    graph = make_graph(prerequisites=[prerequisite(2, 1, 1)], transfers=[transfer(5, 2)])

    gap = calculate_gap(graph, target((2, 2)), [], {5: 3})

    assert gap.items == ()
    assert [c.skill for c in gap.covered_skills] == [2]


@pytest.mark.parametrize(
    ("transfers", "stated", "expected"),
    [
        pytest.param([transfer(1, 2, "strong")], {1: 3}, 2, id="strong from 3 gives 2"),
        pytest.param([transfer(1, 2, "strong")], {1: 2}, 2, id="strong from 2 gives 2"),
        pytest.param([transfer(1, 2, "partial")], {1: 4}, 1, id="partial from 4 gives 1"),
        pytest.param([transfer(1, 2, "strong")], {1: 1}, None, id="a source at 1 gives nothing"),
        pytest.param([transfer(1, 2, "strong")], {}, None, id="no source entry gives nothing"),
        pytest.param([transfer(2, 1, "strong")], {2: 3}, None, id="direction matters"),
        pytest.param(
            [transfer(1, 2, "partial"), transfer(3, 2, "strong")],
            {1: 4, 3: 2},
            2,
            id="the best transfer wins",
        ),
    ],
)
def test_assumed_level(transfers, stated, expected):
    graph = make_graph(transfers=transfers)

    assumed = assumed_level(graph, 2, stated)

    assert (assumed.level if assumed else None) == expected


def test_a_tie_goes_to_the_lowest_source_skill():
    graph = make_graph(transfers=[transfer(5, 2), transfer(3, 2)])

    assert assumed_level(graph, 2, {3: 2, 5: 4}) == AssumedLevel(2, transfer(3, 2))


def test_transfers_never_chain():
    # 1 -> 2 -> 3: an assumed level in 2 never feeds the transfer into 3.
    graph = make_graph(transfers=[transfer(1, 2), transfer(2, 3)])

    gap = calculate_gap(graph, target((2, 3), (3, 3)), [], {1: 3})

    assert [(i.skill, i.assumed_level) for i in gap.items] == [(2, 2), (3, 0)]


def test_gap_items_have_the_effective_level_and_origin():
    graph = make_graph(prerequisites=[prerequisite(3, 1, 2)], transfers=[transfer(5, 1, "partial")])

    gap = calculate_gap(graph, target((3, 2)), [], {3: 1, 5: 3})

    partial = AssumedLevel(1, transfer(5, 1, "partial"))
    assert gap.items == (
        replace(item(1, 2, origin="prerequisite", assumed=partial), required_by=(3,)),
        item(3, 2, stated=1),
    )
    assert [i.effective_level for i in gap.items] == [1, 1]


def test_a_transfer_that_closes_the_gap_makes_a_covered_skill_not_an_item():
    graph = make_graph(transfers=[transfer(1, 2)])

    gap = calculate_gap(graph, target((2, 2)), [], {1: 3})

    assert gap.items == ()
    assert gap.covered_skills == (CoveredSkill(2, AssumedLevel(2, transfer(1, 2))),)


def test_a_transfer_that_shortens_the_gap_makes_an_item_and_a_covered_skill():
    # AG1 in small: JavaScript 3 (1) and TypeScript 3 (2) required: assumed 2, one level to go.
    graph = make_graph(transfers=[transfer(1, 2)])

    gap = calculate_gap(graph, target((2, 3)), [], {1: 3})

    strong = AssumedLevel(2, transfer(1, 2))
    assert gap.items == (item(2, 3, assumed=strong),)
    assert gap.items[0].effective_level == 2
    assert gap.covered_skills == (CoveredSkill(2, strong),)


@pytest.mark.parametrize(
    "stated",
    [
        pytest.param({1: 3, 2: 3}, id="stated reaches the target"),
        pytest.param({1: 3, 2: 2}, id="stated equals the assumed level"),
    ],
)
def test_a_transfer_that_saves_nothing_covers_nothing(stated):
    graph = make_graph(transfers=[transfer(1, 2)])

    gap = calculate_gap(graph, target((2, 3)), [], stated)

    assert gap.covered_skills == ()


def test_an_excluded_skill_is_neither_an_item_nor_covered():
    graph = make_graph(transfers=[transfer(1, 2)])

    gap = calculate_gap(graph, target((2, 3), (3, 1)), [exclusion(2)], {1: 3})

    assert [i.skill for i in gap.items] == [3]
    assert gap.covered_skills == ()


def test_a_gap_item_reports_a_transfer_only_above_the_stated_level():
    graph = make_graph(transfers=[transfer(1, 2)])

    gap = calculate_gap(graph, target((2, 3)), [], {1: 3, 2: 2})

    assert gap.items == (item(2, 3, stated=2),)
    assert gap.items[0].assumed_level == 0


def test_no_javascript_item_for_a_user_who_knows_typescript():
    # TypeScript (2) 4 and no JavaScript (1), on a goal that requires TypeScript 3.
    graph = make_graph(prerequisites=[prerequisite(2, 1, 2)])

    gap = calculate_gap(graph, target((2, 3)), [], {2: 4})

    assert gap == Gap()
