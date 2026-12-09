import pytest

from tests.question_bank import check_graph_data


@pytest.fixture
def graph_data() -> dict:
    """A Skill Graph of this test's own two skills (see `check_graph_data`)."""
    return check_graph_data()


@pytest.fixture
def skill(graph_data) -> int:
    """The skill "check-goal" targets at level 2."""
    return graph_data["nodes"][0]["id"]


@pytest.fixture
def other_skill(graph_data) -> int:
    """The skill "check-goal" targets at level 1."""
    return graph_data["nodes"][1]["id"]
