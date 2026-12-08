import pytest

from go_beyond_your_stack.skill_checks.skill_check import abandon


def test_an_open_skill_check_can_be_abandoned_v8():
    assert abandon("in_progress") == "abandoned"


@pytest.mark.parametrize("status", ["grading", "pending", "graded", "abandoned"])
def test_only_an_open_skill_check_can_be_abandoned_v8(status):
    with pytest.raises(ValueError, match=f"not a {status} one"):
        abandon(status)
