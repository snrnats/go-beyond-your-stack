import pytest

from go_beyond_your_stack.skills.verifications import is_current, verified_level


@pytest.mark.parametrize(
    ("level", "stated_level", "current"),
    [
        pytest.param(3, 3, True, id="stated at the verified level"),
        pytest.param(2, 4, True, id="stated above it"),
        pytest.param(3, 2, False, id="stated below it"),
        pytest.param(1, 0, False, id="the skill was removed from the profile"),
    ],
)
def test_a_verification_is_current_while_the_stated_level_is_at_or_above_it(
    level, stated_level, current
):
    assert is_current(level, stated_level) is current


@pytest.mark.parametrize(
    ("levels", "stated_level", "highest"),
    [
        pytest.param([1, 2, 3], 3, 3, id="all current: the highest"),
        pytest.param([1, 3], 2, 1, id="the stated level dropped below one of them"),
        pytest.param([2, 1], 4, 2, id="in any order"),
        pytest.param([3], 2, None, id="none current"),
        pytest.param([], 4, None, id="no verification"),
    ],
)
def test_a_skill_shows_its_highest_current_verified_level(levels, stated_level, highest):
    assert verified_level(levels, stated_level) == highest
