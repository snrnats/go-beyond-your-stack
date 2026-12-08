import pytest
from fastapi.testclient import TestClient

from go_beyond_your_stack.main import create_app
from go_beyond_your_stack.settings import Settings

PROBLEMS = "https://go-beyond-your-stack.internal/problems/"


def skills_url(user_id: str) -> str:
    return f"/users/{user_id}/skills"


def test_a_new_user_has_no_skills(client, user_id):
    response = client.get(skills_url(user_id))

    assert response.status_code == 200
    assert response.json() == []


def test_set_skills_and_read_them_back_ap1(database_url, user_id):
    # AP1, the skills part, on the example graph: JavaScript is 7, Express.js is 49.
    expected = [
        {"skill": 7, "level": 3, "years": 5, "source": "stated"},
        {"skill": 49, "level": 2, "years": 2, "source": "stated"},
    ]
    with TestClient(
        create_app(Settings(database_url=database_url, recalculate_outdated_goals_on_startup=False))
    ) as client:
        response = client.patch(
            skills_url(user_id),
            json=[{"skill": 7, "level": 3, "years": 5}, {"skill": 49, "level": 2, "years": 2}],
        )
        read_back = client.get(skills_url(user_id))

    assert response.status_code == 200
    assert response.json() == expected
    assert read_back.json() == expected


def test_level_0_removes_an_entry(client, user_id):
    client.patch(skills_url(user_id), json=[{"skill": 1, "level": 2}, {"skill": 2, "level": 1}])

    response = client.patch(skills_url(user_id), json=[{"skill": 1, "level": 0}])

    assert response.status_code == 200
    assert response.json() == [{"skill": 2, "level": 1, "years": 0, "source": "stated"}]


def test_unknown_skill_is_rejected_and_nothing_is_saved(client, user_id):
    response = client.patch(
        skills_url(user_id), json=[{"skill": 1, "level": 2}, {"skill": 9999, "level": 1}]
    )

    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json() == {
        "type": PROBLEMS + "validation-failed",
        "title": "The request has invalid content",
        "status": 422,
        "detail": "1 problem found in the request",
        "instance": skills_url(user_id),
        "errors": [{"detail": "Unknown skill id 9999", "pointer": "/1/skill"}],
    }
    assert client.get(skills_url(user_id)).json() == []


def test_the_same_skill_twice_is_rejected(client, user_id):
    response = client.patch(
        skills_url(user_id), json=[{"skill": 1, "level": 2}, {"skill": 1, "level": 3}]
    )

    assert response.status_code == 422
    assert response.json()["errors"] == [
        {"detail": "Skill 1 is already listed at /0", "pointer": "/1/skill"}
    ]


@pytest.mark.parametrize(
    ("item", "pointer"),
    [
        ({"skill": 1, "level": 5}, "/0/level"),
        ({"skill": 1, "level": -1}, "/0/level"),
        ({"skill": 1, "level": 2, "years": -1}, "/0/years"),
        ({"skill": 1, "level": 2, "years": 81}, "/0/years"),
        ({"skill": 1}, "/0/level"),
    ],
)
def test_an_invalid_item_is_rejected(client, user_id, item, pointer):
    response = client.patch(skills_url(user_id), json=[item])

    assert response.status_code == 422
    assert [error["pointer"] for error in response.json()["errors"]] == [pointer]


def test_an_empty_change_changes_nothing(client, user_id):
    client.patch(skills_url(user_id), json=[{"skill": 1, "level": 2, "years": 3}])

    response = client.patch(skills_url(user_id), json=[])

    assert response.status_code == 200
    assert response.json() == [{"skill": 1, "level": 2, "years": 3, "source": "stated"}]


@pytest.mark.parametrize(
    "user_id", ["has space", "at@sign", "x" * 65], ids=["space", "at-sign", "too-long"]
)
def test_an_invalid_user_id_is_rejected(client, user_id):
    response = client.get(skills_url(user_id))

    assert response.status_code == 422
    assert response.json()["type"] == PROBLEMS + "validation-failed"
    assert [error["parameter"] for error in response.json()["errors"]] == ["userId"]


def test_the_longest_user_id_is_accepted(client):
    response = client.get(skills_url("A-z0.9_~" * 8))

    assert response.status_code == 200


def test_malformed_json_is_rejected(client, user_id):
    response = client.patch(
        skills_url(user_id), content=b"[{", headers={"content-type": "application/json"}
    )

    assert response.status_code == 400
    assert response.json()["type"] == PROBLEMS + "malformed-request"
