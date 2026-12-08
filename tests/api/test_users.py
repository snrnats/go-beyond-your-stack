import pytest

from tests.api.helpers import assert_problem, goals_url, new_goal, set_skills


def test_erasing_leaves_skills_and_goals_empty_and_can_be_repeated_ap3(client, user_id):
    set_skills(client, user_id, (1, 2))
    new_goal(client, user_id)

    response = client.delete(f"/users/{user_id}")

    assert (response.status_code, response.content) == (204, b"")
    assert client.get(f"/users/{user_id}/skills").json() == []
    assert client.get(goals_url(user_id)).json() == []
    assert_problem(client.get(goals_url(user_id, "current")), 404, "no-active-goal")
    assert client.delete(f"/users/{user_id}").status_code == 204
    goal = new_goal(client, user_id)
    assert [g["id"] for g in client.get(goals_url(user_id)).json()] == [goal["id"]]


@pytest.mark.parametrize("user_id", ["has space", "x" * 65], ids=["space", "too-long"])
def test_erasing_an_invalid_user_id_is_rejected(client, user_id):
    response = client.delete(f"/users/{user_id}")

    body = assert_problem(response, 422, "validation-failed")
    assert [error["parameter"] for error in body["errors"]] == ["userId"]
