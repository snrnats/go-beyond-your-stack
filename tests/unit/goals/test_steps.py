import pytest

from go_beyond_your_stack.goals.steps import make_obsolete
from tests.unit.goals.factories import step


def test_a_todo_step_can_become_obsolete():
    assert make_obsolete(step(1, 2, 1)).state == "obsolete"


@pytest.mark.parametrize("state", ["done", "skipped", "obsolete"])
def test_only_a_todo_step_can_become_obsolete(state):
    with pytest.raises(ValueError, match=f"not a {state} one"):
        make_obsolete(step(1, 2, 1, state=state))
