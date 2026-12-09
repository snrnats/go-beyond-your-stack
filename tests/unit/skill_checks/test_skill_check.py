import pytest

from go_beyond_your_stack.skill_checks.skill_check import (
    TRANSITIONS,
    SkillCheckClosedError,
    abandon,
    after_grading,
    awaits_grading,
    submit,
)

STATUSES = ["in_progress", "grading", "pending", "graded", "abandoned"]


def test_an_open_skill_check_can_be_abandoned_v8():
    assert abandon("in_progress") == "abandoned"


@pytest.mark.parametrize("status", ["grading", "pending", "graded", "abandoned"])
def test_only_an_open_skill_check_can_be_abandoned_v8(status):
    with pytest.raises(ValueError, match=f"not a {status} one"):
        abandon(status)


def test_submitting_answers_starts_grading_v15():
    assert submit("in_progress") == "grading"


@pytest.mark.parametrize("status", ["grading", "pending", "graded", "abandoned"])
def test_only_an_open_skill_check_takes_answers(status):
    with pytest.raises(SkillCheckClosedError, match=f"The skill check is {status}") as refused:
        submit(status)

    assert refused.value.code == "skill-check-closed"


@pytest.mark.parametrize(
    ("status", "complete", "new_status"),
    [
        ("grading", True, "graded"),
        ("grading", False, "pending"),
        ("pending", True, "graded"),
        ("pending", False, "pending"),
    ],
)
def test_a_grading_run_ends_graded_or_pending_v15_v20(status, complete, new_status):
    assert awaits_grading(status)
    assert after_grading(status, complete=complete) == new_status


@pytest.mark.parametrize("status", ["in_progress", "graded", "abandoned"])
@pytest.mark.parametrize("complete", [True, False])
def test_only_a_submitted_skill_check_is_graded(status, complete):
    assert not awaits_grading(status)
    with pytest.raises(ValueError, match=f"not a {status} one"):
        after_grading(status, complete=complete)


@pytest.mark.parametrize("status", ["graded", "abandoned"])
def test_graded_and_abandoned_are_terminal(status):
    assert [action for current, action in TRANSITIONS if current == status] == []


def test_every_status_can_be_reached_from_in_progress():
    assert {"in_progress", *TRANSITIONS.values()} == set(STATUSES)
