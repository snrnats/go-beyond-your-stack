import pytest

from go_beyond_your_stack.goals.goal_adjustments import GoalAdjustment, adjustment_problems
from tests.unit.goals.factories import make_graph


@pytest.mark.parametrize(
    ("adjustment", "problems"),
    [
        pytest.param(GoalAdjustment(1, "addition", 2), [], id="addition"),
        pytest.param(GoalAdjustment(1, "exclusion"), [], id="exclusion"),
        pytest.param(
            GoalAdjustment(99, "exclusion"),
            [{"detail": "Unknown skill id 99", "parameter": "skillId"}],
            id="unknown skill",
        ),
        pytest.param(
            GoalAdjustment(1, "addition"),
            [{"detail": "An addition needs a level", "pointer": "/level"}],
            id="addition without a level",
        ),
        pytest.param(
            GoalAdjustment(99, "exclusion", 2),
            [
                {"detail": "Unknown skill id 99", "parameter": "skillId"},
                {"detail": "An exclusion takes no level", "pointer": "/level"},
            ],
            id="every problem is listed",
        ),
    ],
)
def test_adjustment_problems(adjustment, problems):
    assert adjustment_problems(adjustment, make_graph(skills=[1, 2])) == problems
