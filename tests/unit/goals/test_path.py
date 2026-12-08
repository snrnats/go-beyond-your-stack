from collections.abc import Sequence

import pytest
from hypothesis import given
from hypothesis import strategies as st

from go_beyond_your_stack.goals.gap import AssumedLevel
from go_beyond_your_stack.goals.path import (
    Increment,
    increment_topics,
    order_increments,
    primary_skills,
    skill_increments,
)
from go_beyond_your_stack.skill_graph.graph import SkillGraph
from tests.unit.goals.factories import item, make_graph, prerequisite, topic, transfer


def increments(*pairs: tuple[int, int]) -> list[Increment]:
    return [Increment(skill, level) for skill, level in pairs]


@pytest.mark.parametrize(
    ("gap_item", "expected"),
    [
        pytest.param(item(1, 3), [(1, 1), (1, 2), (1, 3)], id="from level 0"),
        pytest.param(item(1, 3, stated=1), [(1, 2), (1, 3)], id="from the stated level"),
        pytest.param(
            item(1, 3, assumed=AssumedLevel(2, transfer(4, 1))),
            [(1, 3)],
            id="a transfer removes the low increments (L1)",
        ),
    ],
)
def test_skill_increments(gap_item, expected):
    assert skill_increments([gap_item]) == increments(*expected)


def test_primary_skills_are_targets_and_additions():
    items = [item(1, 1, origin="prerequisite"), item(2, 1), item(3, 1, origin="addition")]

    assert primary_skills(items) == {2, 3}


def test_an_increment_has_a_step_per_topic_in_order_or_a_placeholder():
    graph = make_graph(topics=[topic("b", 1, 1, order=2), topic("a", 1, 1, order=1)])

    assert [t.id for t in increment_topics(graph, Increment(1, 1)) if t] == ["a", "b"]
    assert increment_topics(graph, Increment(1, 2)) == (None,)


# 3 needs 1 at level 2; 7 needs 6 at level 1.
GRAPH = make_graph(prerequisites=[prerequisite(3, 1, 2), prerequisite(7, 6, 1)])


@pytest.mark.parametrize(
    ("given_increments", "primary", "expected"),
    [
        pytest.param([(2, 3), (2, 1), (2, 2)], (), [(2, 1), (2, 2), (2, 3)], id="levels in order"),
        pytest.param(
            [(3, 1), (1, 3), (1, 2), (1, 1)],
            (),
            [(1, 1), (1, 2), (1, 3), (3, 1)],
            id="after prerequisite increments up to minLevel; then by skill id",
        ),
        pytest.param(
            [(3, 1), (1, 3), (1, 2), (1, 1)],
            {3},
            [(1, 1), (1, 2), (3, 1), (1, 3)],
            id="a target before a prerequisite-only increment (L5 b)",
        ),
        pytest.param(
            [(5, 1), (6, 1), (7, 1)],
            (),
            [(6, 1), (5, 1), (7, 1)],
            id="the increment that unblocks most goes first (L5 a)",
        ),
        pytest.param([(4, 1), (2, 1)], (), [(2, 1), (4, 1)], id="then by skill id (L5 c)"),
        pytest.param(
            [(3, 2), (3, 1)], (), [(3, 1), (3, 2)], id="a prerequisite not in the path is no wait"
        ),
    ],
)
def test_order_increments(given_increments, primary, expected):
    assert order_increments(increments(*given_increments), GRAPH, primary) == increments(*expected)


def test_unblocking_counts_only_the_increments_that_wait_directly():
    # 6 unblocks 7 (8 waits for 7, not for 6); 5 unblocks 9. A tie, so skill id decides.
    graph = make_graph(
        prerequisites=[prerequisite(7, 6, 1), prerequisite(8, 7, 1), prerequisite(9, 5, 1)]
    )

    ordered = order_increments(increments((5, 1), (6, 1), (7, 1), (8, 1), (9, 1)), graph)

    assert ordered[0] == Increment(5, 1)


def test_unblocking_more_beats_being_a_target():
    # L5 (a) before (b): prerequisite-only 8 unblocks 2 and 3; target 4 unblocks nothing.
    graph = make_graph(prerequisites=[prerequisite(2, 8, 1), prerequisite(3, 8, 1)])

    ordered = order_increments(increments((4, 1), (2, 1), (3, 1), (8, 1)), graph, {2, 3, 4})

    assert ordered == increments((8, 1), (2, 1), (3, 1), (4, 1))


# Properties on random prerequisite DAGs: a skill only requires skills with a lower id.
@st.composite
def graphs_and_increments(draw) -> tuple[SkillGraph, list[Increment], frozenset[int]]:
    size = draw(st.integers(1, 6))
    skills = st.integers(1, size)
    edges = draw(
        st.dictionaries(
            st.tuples(skills, skills).filter(lambda e: e[0] > e[1]), st.integers(1, 4), max_size=8
        )
    )
    graph = make_graph(
        skills=range(1, size + 1),
        prerequisites=[prerequisite(s, r, level) for (s, r), level in edges.items()],
    )
    chosen = draw(st.sets(st.builds(Increment, skills, st.integers(1, 4)), max_size=12))
    ordered = draw(st.permutations(sorted(chosen)))
    return graph, list(ordered), draw(st.frozensets(skills))


def order_violations(ordered: Sequence[Increment], graph: SkillGraph) -> list[str]:
    """AL2: every increment comes after lower levels of its skill and after the prerequisite
    increments up to minLevel that are in the path."""
    position = {increment: i for i, increment in enumerate(ordered)}
    violations = []
    for increment, i in position.items():
        before = [o for o in position if o.skill == increment.skill and o.level < increment.level]
        before += [
            o
            for p in graph.prerequisites_of(increment.skill)
            for o in position
            if o.skill == p.requires and o.level <= p.min_level
        ]
        violations += [f"{o} after {increment}" for o in before if position[o] > i]
    return violations


@given(graphs_and_increments())
def test_an_order_never_puts_an_increment_before_what_it_needs(case):
    graph, given_increments, primary = case

    ordered = order_increments(given_increments, graph, primary)

    assert sorted(ordered) == sorted(given_increments)
    assert order_violations(ordered, graph) == []


@given(graphs_and_increments(), st.randoms(use_true_random=False))
def test_an_order_is_the_same_for_the_same_inputs(case, random):
    graph, given_increments, primary = case
    shuffled = list(given_increments)
    random.shuffle(shuffled)

    assert order_increments(shuffled, graph, primary) == order_increments(
        given_increments, graph, primary
    )
