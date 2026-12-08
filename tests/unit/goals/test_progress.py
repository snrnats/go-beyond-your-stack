from datetime import UTC, datetime, timedelta, timezone

import pytest
from hypothesis import given
from hypothesis import strategies as st

from go_beyond_your_stack.goals.path import Increment
from go_beyond_your_stack.goals.progress import (
    NextRun,
    days_since,
    gap_changes_beyond,
    is_finished,
    next_run,
    raised_level,
)
from go_beyond_your_stack.goals.steps import Step, StepState
from tests.unit.goals.factories import AT, make_graph, step, topic

# Increment (2, 3) has Topics t1 and t2; (2, 1) has none, so one placeholder step.
GRAPH = make_graph(topics=[topic("t1", 2, 3, 1), topic("t2", 2, 3, 2)])
TS_3 = Increment(2, 3)


def steps(*states: StepState) -> list[Step]:
    """Steps of increment (2, 3) for Topics t1, t2, … in the given states."""
    return [step(n, 2, 3, f"t{n}", state) for n, state in enumerate(states, start=1)]


@pytest.mark.parametrize(
    ("given_steps", "finished"),
    [
        pytest.param([], False, id="no steps"),
        pytest.param(steps("done", "skipped"), True, id="every topic done or skipped"),
        pytest.param(steps("done", "todo"), False, id="a todo topic"),
        pytest.param(steps("done"), False, id="a topic without a step"),
        pytest.param(steps("done", "obsolete"), False, id="an obsolete step never counts"),
        pytest.param(
            [*steps("done", "obsolete"), step(3, 2, 3, "t2", "done")],
            True,
            id="a new step for an obsolete one's topic",
        ),
        pytest.param(
            [*steps("done"), step(3, 2, 2, "t2", "done")],
            False,
            id="another increment's steps don't count",
        ),
    ],
)
def test_is_finished_c4(given_steps, finished):
    assert is_finished(GRAPH, TS_3, given_steps) is finished


def test_a_placeholder_increment_is_finished_by_its_one_step_c4():
    placeholder = step(1, 2, 1, None, "done")

    assert is_finished(GRAPH, Increment(2, 1), [placeholder])
    assert not is_finished(GRAPH, Increment(2, 1), [step(1, 2, 1, None, "obsolete")])


@pytest.mark.parametrize(
    ("states", "level", "raised"),
    [
        pytest.param(("done", "done"), 0, 3, id="finished raises a missing entry"),
        pytest.param(("done", "skipped"), 2, 3, id="finished raises a lower entry"),
        pytest.param(("done", "done"), 3, None, id="already as high"),
        pytest.param(("done", "done"), 4, None, id="already higher"),
        pytest.param(("done", "todo"), 0, None, id="not finished"),
        pytest.param(("todo", "done"), 2, None, id="reopened: never lowered"),
        # An obsolete step's Topic is not done: completing the other again raises nothing.
        pytest.param(("done", "obsolete"), 0, None, id="an obsolete topic"),
    ],
)
def test_raised_level_c4(states, level, raised):
    assert raised_level(GRAPH, TS_3, steps(*states), level) == raised


@pytest.mark.parametrize(
    ("increment", "before", "after", "changes"),
    [
        pytest.param((2, 3), [(2, 3), (3, 1)], [(3, 1)], False, id="only the increment"),
        pytest.param((2, 3), [(3, 1)], [(2, 3), (3, 1)], False, id="lowered back"),
        pytest.param((2, 2), [(2, 2), (4, 1), (4, 2)], [(4, 2)], True, id="starts a transfer"),
        pytest.param((2, 3), [(2, 3)], [(5, 1)], True, id="a new gap item"),
    ],
)
def test_gap_changes_beyond_the_increment_c5(increment, before, after, changes):
    def needed(pairs):
        return [Increment(skill, level) for skill, level in pairs]

    assert gap_changes_beyond(Increment(*increment), needed(before), needed(after)) is changes


@pytest.mark.parametrize(
    ("minutes", "budget", "expected"),
    [
        pytest.param([], 20, NextRun(0, over_budget=False), id="no todo steps"),
        pytest.param([], None, NextRun(0, over_budget=False), id="no todo steps, no budget"),
        pytest.param([30, 10], None, NextRun(1, over_budget=False), id="no budget: the first"),
        pytest.param([None], None, NextRun(1, over_budget=False), id="no budget: a placeholder"),
        pytest.param([10, 10, 5], 20, NextRun(2, over_budget=False), id="as many as fit"),
        pytest.param([10, 10], 20, NextRun(2, over_budget=False), id="exactly the budget"),
        pytest.param([10, 30, 5], 20, NextRun(1, over_budget=False), id="the run stops"),
        pytest.param([25, 5], 20, NextRun(1, over_budget=True), id="the first doesn't fit"),
        pytest.param([None, 5], 20, NextRun(1, over_budget=True), id="a placeholder first"),
        pytest.param([5, None, 5], 20, NextRun(1, over_budget=False), id="a placeholder ends it"),
    ],
)
def test_next_run_c7(minutes, budget, expected):
    assert next_run(minutes, budget) == expected


@given(
    minutes=st.lists(st.none() | st.integers(min_value=1, max_value=120), max_size=12),
    budget=st.integers(min_value=1, max_value=300),
)
def test_next_run_is_the_longest_prefix_that_fits_c7(minutes, budget):
    run = next_run(minutes, budget)
    chosen = minutes[: run.length]

    if not minutes:
        assert run == NextRun(0, over_budget=False)
        return
    assert 1 <= run.length <= len(minutes)
    if run.over_budget:
        assert run.length == 1
        assert chosen[0] is None or chosen[0] > budget
        return
    assert None not in chosen
    total = sum(m for m in chosen if m is not None)
    assert total <= budget
    if run.length < len(minutes):
        following = minutes[run.length]
        assert following is None or total + following > budget


@pytest.mark.parametrize(
    ("elapsed", "days"),
    [
        pytest.param(timedelta(days=3), 3, id="3 days"),
        pytest.param(timedelta(days=2, hours=14), 2, id="a time later on the day"),
        pytest.param(timedelta(days=2, hours=15), 3, id="past midnight is the next day"),
        pytest.param(timedelta(minutes=5), 0, id="the same day"),
        pytest.param(timedelta(minutes=-5), 0, id="never below 0"),
    ],
)
def test_days_since_counts_calendar_days_in_utc_c8(elapsed, days):
    assert days_since(AT, AT + elapsed) == days  # AT is 09:30 UTC


def test_23_00_to_08_00_the_next_day_is_1_day_c8():
    late = datetime(2026, 12, 1, 23, 0, tzinfo=UTC)

    assert days_since(late, late + timedelta(hours=9)) == 1


def test_days_are_counted_in_utc_c8():
    # 23:30 UTC on the 1st is 08:30 on the 2nd in Tokyo; 00:30 UTC on the 2nd is a day later.
    tokyo = timezone(timedelta(hours=9))
    at = datetime(2026, 12, 2, 8, 30, tzinfo=tokyo)

    assert days_since(at, datetime(2026, 12, 2, 0, 30, tzinfo=UTC)) == 1
