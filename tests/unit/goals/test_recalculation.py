from collections.abc import Sequence
from itertools import groupby

from hypothesis import given
from hypothesis import strategies as st

from go_beyond_your_stack.goals.gap import calculate_gap
from go_beyond_your_stack.goals.path import Increment
from go_beyond_your_stack.goals.recalculation import build_new_path, recalculate_path
from go_beyond_your_stack.goals.steps import Completion, Step
from go_beyond_your_stack.skill_graph.graph import SkillGraph, TargetSkill
from tests.unit.goals.factories import (
    AT,
    ids,
    item,
    make_graph,
    prerequisite,
    step,
    topic,
    transfer,
)
from tests.unit.goals.test_path import order_violations

# Skill 2 has Topics a, b at level 1 and none at level 2; skill 3 needs 2 at level 1 and has c.
TOPICS = [topic("a", 2, 1, 1), topic("b", 2, 1, 2), topic("c", 3, 1)]
GRAPH = make_graph(prerequisites=[prerequisite(3, 2, 1)], topics=TOPICS)
BOTH = [item(2, 2), item(3, 1)]


def summary(steps: Sequence[Step]) -> list[tuple[int, int, int, str | None, str]]:
    """(id number, skill, level, topic, state) of each step, in order."""
    return [(s.id.int, s.skill, s.level, s.topic, s.state) for s in steps]


def first_path() -> list[Step]:
    return recalculate_path([], BOTH, GRAPH, ids())


def test_a_new_path_has_a_step_per_topic_or_a_placeholder_in_order():
    assert summary(first_path()) == [
        (1, 2, 1, "a", "todo"),
        (2, 2, 1, "b", "todo"),
        (3, 2, 2, None, "todo"),
        (4, 3, 1, "c", "todo"),
    ]


def test_the_same_inputs_give_the_same_steps_with_the_same_ids():
    steps = first_path()

    assert recalculate_path(steps, BOTH, GRAPH, ids()) == steps


def test_todo_steps_no_longer_needed_become_obsolete_after_the_path():
    # AC5: skill 2 is gone from the gap.
    steps = recalculate_path(first_path(), [item(3, 1)], GRAPH, ids())

    assert summary(steps) == [
        (4, 3, 1, "c", "todo"),
        (1, 2, 1, "a", "obsolete"),
        (2, 2, 1, "b", "obsolete"),
        (3, 2, 2, None, "obsolete"),
    ]


def test_done_and_skipped_steps_stay_in_the_path_unchanged():
    a, b, placeholder, c = first_path()
    a = step(1, 2, 1, "a", "done")
    placeholder = step(3, 2, 2, state="skipped")

    steps = recalculate_path([a, b, placeholder, c], [item(3, 1)], GRAPH, ids())

    assert steps[:3] == [a, c, placeholder]  # skill 3 is a target, so first on a tie (L5 b)
    assert summary(steps[3:]) == [(2, 2, 1, "b", "obsolete")]


def test_finished_work_keeps_its_place_in_the_order():
    # Skill 2 level 1 is done and no longer needed, but skill 3 still waits for it (L4).
    done = [step(1, 2, 1, "a", "done"), step(2, 2, 1, "b", "done")]

    steps = recalculate_path(done, [item(3, 1)], GRAPH, ids(start=100))

    assert summary(steps) == [
        (1, 2, 1, "a", "done"),
        (2, 2, 1, "b", "done"),
        (100, 3, 1, "c", "todo"),
    ]


def test_an_obsolete_step_is_never_reused():
    obsolete = step(9, 3, 1, "c", "obsolete")

    steps = recalculate_path([obsolete], [item(3, 1)], GRAPH, ids())

    assert summary(steps) == [(1, 3, 1, "c", "todo"), (9, 3, 1, "c", "obsolete")]


def test_steps_already_obsolete_come_before_the_newly_obsolete_ones():
    current = [step(1, 3, 1, "c"), step(9, 2, 1, "a", "obsolete")]

    steps = recalculate_path(current, [], GRAPH, ids())

    assert summary(steps) == [(9, 2, 1, "a", "obsolete"), (1, 3, 1, "c", "obsolete")]


def test_a_topic_added_by_a_new_graph_version_replaces_a_todo_placeholder():
    graph = make_graph(topics=[topic("d", 2, 2)])

    steps = recalculate_path([step(9, 2, 2)], [item(2, 2, stated=1)], graph, ids())

    assert summary(steps) == [(1, 2, 2, "d", "todo"), (9, 2, 2, None, "obsolete")]


def test_finished_steps_the_increment_no_longer_plans_stay_after_its_planned_steps():
    current = [step(8, 2, 1, "gone", "done"), step(9, 2, 1, "a", "skipped")]

    steps = recalculate_path(current, [item(2, 1)], GRAPH, ids())

    assert summary(steps) == [
        (9, 2, 1, "a", "skipped"),
        (1, 2, 1, "b", "todo"),
        (8, 2, 1, "gone", "done"),
    ]


def test_a_new_step_for_a_topic_done_under_an_archived_goal_starts_done():
    # C12: the completion is copied; a placeholder or an existing step never is.
    earlier = Completion("check", AT, "passed")
    current = [step(7, 2, 1, "b")]

    steps = recalculate_path(current, BOTH, GRAPH, ids(), {"a": earlier, "b": earlier})

    assert summary(steps) == [
        (1, 2, 1, "a", "done"),
        (7, 2, 1, "b", "todo"),
        (2, 2, 2, None, "todo"),
        (3, 3, 1, "c", "todo"),
    ]
    assert steps[0].completion == earlier


# Properties on random graphs, goals and profiles.
@st.composite
def gaps(draw) -> tuple[SkillGraph, list[TargetSkill], dict[int, int]]:
    size = draw(st.integers(1, 6))
    skills = st.integers(1, size)
    levels = st.integers(1, 4)
    edges = draw(
        st.dictionaries(st.tuples(skills, skills).filter(lambda e: e[0] > e[1]), levels, max_size=8)
    )
    topics = draw(st.sets(st.tuples(skills, levels, st.integers(1, 3)), max_size=10))
    graph = make_graph(
        skills=range(1, size + 1),
        prerequisites=[prerequisite(s, r, level) for (s, r), level in edges.items()],
        topics=[topic(f"t{s}-{lv}-{o}", s, lv, o) for s, lv, o in topics],
    )
    target = draw(st.dictionaries(skills, levels, min_size=1))
    stated = draw(st.dictionaries(skills, levels))
    return graph, [TargetSkill(s, lv) for s, lv in target.items()], stated


def path_of(steps: Sequence[Step]) -> list[Step]:
    return [s for s in steps if s.state != "obsolete"]


def increments_in_order(steps: Sequence[Step]) -> list[Increment]:
    """The increments of the path, each once, where its steps are together."""
    return [
        increment for increment, _ in groupby(Increment(s.skill, s.level) for s in path_of(steps))
    ]


@given(gaps())
def test_a_path_never_puts_a_step_before_what_it_needs_and_is_deterministic(case):
    # AL2, L5: steps of an increment stay together, after what the increment needs.
    graph, target, stated = case
    items = calculate_gap(graph, target, [], stated).items

    steps = recalculate_path([], items, graph, ids())

    ordered = increments_in_order(steps)
    assert len(ordered) == len(set(ordered))
    assert order_violations(increments_in_order(steps), graph) == []
    assert recalculate_path([], items, graph, ids()) == steps


@given(gaps(), st.data())
def test_a_recalculation_keeps_finished_steps_and_the_order(case, data):
    graph, target, stated = case
    first = recalculate_path([], calculate_gap(graph, target, [], stated).items, graph, ids())
    states = data.draw(st.lists(st.sampled_from(["todo", "done", "skipped"]), min_size=len(first)))
    worked = [
        Step(
            s.id,
            s.skill,
            s.level,
            s.topic,
            state,
            Completion("user", AT) if state == "done" else None,
        )
        for s, state in zip(first, states, strict=False)
    ]
    new_stated = data.draw(st.dictionaries(st.integers(1, 6), st.integers(1, 4)))
    new_items = calculate_gap(graph, target, [], new_stated).items

    steps = recalculate_path(worked, new_items, graph, ids(start=1000))

    finished = {s for s in worked if s.state != "todo"}
    assert {s for s in path_of(steps) if s.state != "todo"} == finished
    ordered = increments_in_order(steps)
    assert len(ordered) == len(set(ordered))
    assert order_violations(ordered, graph) == []
    assert {s.id for s in worked} <= {s.id for s in steps}


# Building a new goal's path (C12, C4, assumption 5). Skill 1 (JavaScript) has Topic j at
# level 2 and transfers strongly to 2 (TypeScript), which needs 1 at level 2. The target is
# TypeScript 2 and skill 3 (Node.js) 1.
NEW_GRAPH = make_graph(
    prerequisites=[prerequisite(2, 1, 2)],
    transfers=[transfer(1, 2)],
    topics=[topic("j", 1, 2), *TOPICS[:2]],
)
NEW_TARGET = [TargetSkill(2, 2), TargetSkill(3, 1)]


def test_a_new_path_without_earlier_completions_raises_nothing():
    built = build_new_path(NEW_GRAPH, NEW_TARGET, {}, ids(), {})

    assert built.raised_levels == {}
    assert built.steps == recalculate_path([], built.gap.items, NEW_GRAPH, ids())


def test_a_new_path_is_built_to_a_fixed_point_c12_c4_c5():
    completion = Completion("user", AT)

    built = build_new_path(NEW_GRAPH, NEW_TARGET, {}, ids(), {"j": completion})

    # j starts done, so JavaScript 2 is finished and raised; then TypeScript is assumed at 2 and
    # only Node.js 1 is left. Nothing is obsolete.
    assert built.raised_levels == {1: 2}
    assert [i.skill for i in built.gap.items] == [3]
    assert [(s.skill, s.level, s.state) for s in built.steps] == [(3, 1, "todo")]


def test_a_new_path_has_no_steps_for_an_increment_that_starts_finished_c12_c4():
    completion = Completion("user", AT)
    graph = make_graph(topics=TOPICS)

    built = build_new_path(
        graph, [TargetSkill(2, 2)], {}, ids(), {"a": completion, "b": completion}
    )

    # a and b finish skill 2's level 1, so it counts through the profile, not through steps.
    assert built.raised_levels == {2: 1}
    assert [(i.skill, i.stated_level) for i in built.gap.items] == [(2, 1)]
    assert [(s.skill, s.level, s.state) for s in built.steps] == [(2, 2, "todo")]
