from datetime import UTC, datetime

import pytest

from go_beyond_your_stack.goals.steps import (
    Completion,
    Step,
    StepAction,
    StepRefusedError,
    change_step,
    complete,
    complete_by_check,
    make_obsolete,
    reopen,
    skip,
    skip_limit,
)
from tests.unit.goals.factories import step

NOW = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
# A large increment around step 1, so the skip limit (C2) doesn't get in the way.
SPARE_STEPS = [step(n, 2, 1) for n in range(2, 11)]


def act(action: StepAction, target: Step) -> Step:
    return change_step(target, action, [target, *SPARE_STEPS], NOW, "Read it")


# Every (state, user action) pair of the step state machine ("Step states", C1-C3, C6).
@pytest.mark.parametrize(
    ("state", "action", "new_state"),
    [
        ("todo", "complete", "done"),
        ("todo", "skip", "skipped"),
        ("done", "reopen", "todo"),
        ("skipped", "reopen", "todo"),
    ],
)
def test_allowed_transitions(state, action, new_state):
    changed = act(action, step(1, 2, 1, state=state))

    assert (changed.id, changed.state) == (step(1, 2, 1).id, new_state)


@pytest.mark.parametrize(
    ("state", "action", "code"),
    [
        ("todo", "reopen", "invalid-step-transition"),
        ("done", "complete", "invalid-step-transition"),
        ("done", "skip", "invalid-step-transition"),
        ("skipped", "complete", "invalid-step-transition"),
        ("skipped", "skip", "invalid-step-transition"),
        ("obsolete", "complete", "step-obsolete"),
        ("obsolete", "skip", "step-obsolete"),
        ("obsolete", "reopen", "step-obsolete"),
    ],
)
def test_refused_transitions(state, action, code):
    with pytest.raises(StepRefusedError) as refused:
        act(action, step(1, 2, 1, state=state))

    assert refused.value.code == code
    assert str(step(1, 2, 1).id) in refused.value.detail


def test_a_todo_step_can_become_obsolete_c10():
    assert make_obsolete(step(1, 2, 1)).state == "obsolete"


@pytest.mark.parametrize("state", ["done", "skipped", "obsolete"])
def test_only_a_todo_step_can_become_obsolete(state):
    with pytest.raises(ValueError, match=f"not a {state} one"):
        make_obsolete(step(1, 2, 1, state=state))


def test_a_completion_is_by_the_user_with_its_time_and_note_c1():
    done = complete(step(1, 2, 1), NOW, "Read it")

    assert done.completion == Completion("user", NOW, "Read it")


def test_reopening_clears_the_completion_c3():
    assert reopen(step(1, 2, 1, state="done")).completion is None


@pytest.mark.parametrize(
    ("steps_in_increment", "limit"),
    [(1, 0), (4, 0), (5, 1), (9, 1), (10, 2), (14, 2), (15, 3)],
)
def test_skip_limit_c2(steps_in_increment, limit):
    assert skip_limit(steps_in_increment) == limit


@pytest.mark.parametrize(
    ("others", "allowed"),
    [
        pytest.param(["todo"] * 2, False, id="3 steps allow no skip"),
        pytest.param(["todo"] * 4, True, id="5 steps allow one skip"),
        pytest.param(["skipped"] + ["todo"] * 3, False, id="5 steps refuse a second skip"),
        pytest.param(["skipped"] + ["todo"] * 8, True, id="10 steps allow a second skip"),
        pytest.param(["done"] * 4, True, id="done steps don't use up skips"),
        pytest.param(["todo"] * 3 + ["obsolete"], False, id="obsolete steps don't count"),
    ],
)
def test_a_skip_stays_within_the_increments_limit_c2(others, allowed):
    target = step(1, 2, 1)
    increment = [target, *(step(n, 2, 1, state=s) for n, s in enumerate(others, start=2))]

    if allowed:
        assert skip(target, increment).state == "skipped"
    else:
        with pytest.raises(StepRefusedError) as refused:
            skip(target, increment)
        assert refused.value.code == "skip-limit"


def test_a_placeholder_alone_in_its_increment_cant_be_skipped_c2():
    placeholder = step(1, 2, 1, topic_id=None)

    with pytest.raises(StepRefusedError, match=r"Increment \(2, 1\) allows 0 skipped"):
        skip(placeholder, [placeholder])


def test_a_passed_skill_check_completes_a_todo_step_with_source_check_v16():
    done = complete_by_check(step(1, 2, 1), NOW)

    assert (done.state, done.completion) == ("done", Completion("check", NOW))


@pytest.mark.parametrize(
    ("state", "code"),
    [
        ("done", "invalid-step-transition"),
        ("skipped", "invalid-step-transition"),
        ("obsolete", "step-obsolete"),
    ],
)
def test_a_skill_check_completes_only_a_todo_step_v16(state, code):
    with pytest.raises(StepRefusedError) as refused:
        complete_by_check(step(1, 2, 1, state=state), NOW)

    assert refused.value.code == code
