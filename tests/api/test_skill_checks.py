from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from go_beyond_your_stack.clock import utc_now
from go_beyond_your_stack.skill_checks.models import QuestionRow
from tests.api.helpers import NOW, assert_problem, new_goal, start
from tests.question_bank import check_graph_data, questions

# The graph of `check_graph_data`: "check-goal" puts `skill` 1 and 2 and `other_skill` 1 in the
# path. The check length is the default, 2 MC + 3 EB, unless a test says otherwise.
STARTED_AT = "2026-12-08T10:00:00Z"
OPTIONS = ["Option 0", "Option 1", "Option 2", "Option 3"]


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


@pytest.fixture
def client(settings):
    with start(settings) as client:
        yield client


@pytest.fixture
def fill_bank(database_url):
    """Saves bank questions for an increment and returns them in the order a new user is served
    them. Nothing in the API fills the Question Bank yet."""
    engine = create_engine(database_url, poolclass=NullPool)

    def fill(skill: int, level: int = 1, *, mc: int = 2, eb: int = 3) -> list[QuestionRow]:
        rows = questions(skill, level, mc=mc, eb=eb)
        with Session(engine, expire_on_commit=False) as session, session.begin():
            session.add_all(rows)
        return rows

    yield fill
    engine.dispose()


def checks_url(user_id: str, *path: object) -> str:
    return "/".join([f"/users/{user_id}/skill-checks", *map(str, path)])


def start_check(client, user_id, skill: int, level: int = 1) -> dict:
    response = client.post(checks_url(user_id), json={"skill": skill, "level": level})
    assert response.status_code == 201
    return response.json()


def history(client, user_id, **params) -> dict:
    response = client.get(checks_url(user_id), params=params)
    assert response.status_code == 200
    return response.json()


def test_a_started_skill_check_has_its_questions_without_keys_or_rubrics_v7(
    client, fill_bank, user_id, skill
):
    mc1, mc2, eb1, eb2, eb3 = fill_bank(skill)
    new_goal(client, user_id, "check-goal")

    response = client.post(checks_url(user_id), json={"skill": skill, "level": 1})

    assert response.status_code == 201
    check = response.json()
    assert response.headers["location"] == checks_url(user_id, check["id"])
    assert check == {
        "id": check["id"],
        "skill": skill,
        "level": 1,
        "status": "in_progress",
        "startedAt": STARTED_AT,
        "questions": [
            {"id": str(mc1.id), "kind": "mc", "prompt": "MC question 1", "options": OPTIONS},
            {"id": str(mc2.id), "kind": "mc", "prompt": "MC question 2", "options": OPTIONS},
            {"id": str(eb1.id), "kind": "eb", "prompt": "EB question 1"},
            {"id": str(eb2.id), "kind": "eb", "prompt": "EB question 2"},
            {"id": str(eb3.id), "kind": "eb", "prompt": "EB question 3"},
        ],
    }
    for hidden in ("correct", "misconception", "criteri", "rubric", "points", "repeat"):
        assert hidden not in response.text.lower()
    assert client.get(checks_url(user_id, check["id"])).json() == check


def test_a_repeated_question_reads_like_a_new_one_v7(client, fill_bank, user_id, skill):
    fill_bank(skill)
    new_goal(client, user_id, "check-goal")
    first = start_check(client, user_id, skill)

    second = start_check(client, user_id, skill)

    assert second["questions"] == first["questions"]
    assert client.get(checks_url(user_id, first["id"])).json() == {**first, "status": "abandoned"}


def test_the_check_length_is_a_service_setting(settings, fill_bank, user_id, skill):
    fill_bank(skill)
    shorter = settings.model_copy(update={"check_length_mc": 1, "check_length_eb": 2})

    with start(shorter) as client:
        new_goal(client, user_id, "check-goal")
        check = start_check(client, user_id, skill)

    assert [question["kind"] for question in check["questions"]] == ["mc", "eb", "eb"]


def test_an_unknown_skill_is_rejected(client, user_id, other_skill):
    response = client.post(checks_url(user_id), json={"skill": other_skill + 1, "level": 1})

    body = assert_problem(response, 422, "validation-failed")
    assert body["errors"] == [
        {"detail": f"Unknown skill id {other_skill + 1}", "pointer": "/skill"}
    ]


@pytest.mark.parametrize("level", [0, 5])
def test_a_level_outside_1_to_4_is_rejected(client, user_id, skill, level):
    response = client.post(checks_url(user_id), json={"skill": skill, "level": level})

    body = assert_problem(response, 422, "validation-failed")
    assert [error["pointer"] for error in body["errors"]] == ["/level"]


def test_a_user_with_no_active_goal_cant_start_a_skill_check_v5(client, fill_bank, user_id, skill):
    fill_bank(skill)

    response = client.post(checks_url(user_id), json={"skill": skill, "level": 1})

    assert_problem(response, 409, "not-in-path")
    assert history(client, user_id) == {"items": [], "nextCursor": None}


def test_an_increment_outside_the_path_cant_be_checked_v5(client, fill_bank, user_id, skill):
    fill_bank(skill, 3)
    new_goal(client, user_id, "check-goal")

    response = client.post(checks_url(user_id), json={"skill": skill, "level": 3})

    body = assert_problem(response, 409, "not-in-path")
    assert body["detail"] == f"Increment ({skill}, 3) is not in the user's current path"


def test_a_bank_short_of_questions_refuses_the_start_av14(client, fill_bank, user_id, skill):
    fill_bank(skill, mc=2, eb=2)
    new_goal(client, user_id, "check-goal")

    response = client.post(checks_url(user_id), json={"skill": skill, "level": 1})

    body = assert_problem(response, 409, "no-questions")
    assert "holds 2 EB question(s)" in body["detail"]
    assert history(client, user_id) == {"items": [], "nextCursor": None}


def test_an_unknown_skill_check_is_not_found(client, fill_bank, user_id, skill):
    fill_bank(skill)
    new_goal(client, user_id, "check-goal")
    check = start_check(client, user_id, skill)

    assert_problem(client.get(checks_url(user_id, uuid4())), 404, "not-found")
    assert_problem(client.get(checks_url(f"{user_id}-other", check["id"])), 404, "not-found")


def test_a_skill_check_id_must_be_a_uuid(client, user_id):
    body = assert_problem(client.get(checks_url(user_id, "latest")), 422, "validation-failed")

    assert [error["parameter"] for error in body["errors"]] == ["checkId"]


def test_a_new_user_has_an_empty_history(client, user_id):
    assert history(client, user_id) == {"items": [], "nextCursor": None}


@pytest.fixture
def three_checks(client, fill_bank, user_id, skill, other_skill) -> list[dict]:
    """Skill checks for three increments, started a minute apart; the oldest first."""
    increments = [(skill, 1), (skill, 2), (other_skill, 1)]
    new_goal(client, user_id, "check-goal")
    checks = []
    for minutes, increment in enumerate(increments):
        fill_bank(*increment)
        client.app.dependency_overrides[utc_now] = lambda m=minutes: NOW + timedelta(minutes=m)
        checks.append(start_check(client, user_id, *increment))
    return checks


def test_the_history_is_paged_newest_first(client, user_id, skill, other_skill, three_checks):
    oldest, middle, newest = three_checks

    first_page = history(client, user_id, limit=2)
    second_page = history(client, user_id, limit=2, cursor=first_page["nextCursor"])

    assert first_page["items"] == [
        {
            "id": newest["id"],
            "skill": other_skill,
            "level": 1,
            "status": "in_progress",
            "startedAt": "2026-12-08T10:02:00Z",
        },
        {
            "id": middle["id"],
            "skill": skill,
            "level": 2,
            "status": "in_progress",
            "startedAt": "2026-12-08T10:01:00Z",
        },
    ]
    assert [item["id"] for item in second_page["items"]] == [oldest["id"]]
    assert second_page["nextCursor"] is None
    assert history(client, user_id)["items"] == first_page["items"] + second_page["items"]


def test_the_history_can_be_narrowed_to_a_skill_and_a_level(
    client, user_id, skill, other_skill, three_checks
):
    oldest, middle, newest = (check["id"] for check in three_checks)

    def found(**filters) -> list[str]:
        return [item["id"] for item in history(client, user_id, **filters)["items"]]

    assert found(skill=skill) == [middle, oldest]
    assert found(level=1) == [newest, oldest]
    assert found(skill=skill, level=2) == [middle]
    assert found(skill=other_skill, level=2) == []
    assert found(skill=other_skill + 1) == []


def test_a_cursor_only_works_with_the_filters_it_was_issued_for(
    client, user_id, skill, three_checks
):
    oldest, _, _ = three_checks
    cursor = history(client, user_id, skill=skill, limit=1)["nextCursor"]

    same_filters = history(client, user_id, skill=skill, limit=1, cursor=cursor)
    other_filters = client.get(checks_url(user_id), params={"level": 1, "cursor": cursor})

    assert [item["id"] for item in same_filters["items"]] == [oldest["id"]]
    assert_problem(other_filters, 400, "invalid-cursor")


def test_a_malformed_cursor_is_rejected(client, user_id):
    response = client.get(checks_url(user_id), params={"cursor": "not-a-cursor"})

    assert_problem(response, 400, "invalid-cursor")


@pytest.mark.parametrize(
    ("parameter", "value"),
    [("limit", 0), ("limit", 101), ("limit", "many"), ("skill", "sql"), ("level", 0), ("level", 5)],
)
def test_an_invalid_history_parameter_is_rejected(client, user_id, parameter, value):
    response = client.get(checks_url(user_id), params={parameter: value})

    body = assert_problem(response, 422, "validation-failed")
    assert [error["parameter"] for error in body["errors"]] == [parameter]


def test_the_history_takes_up_to_100_items_a_page(client, user_id):
    assert history(client, user_id, limit=100) == {"items": [], "nextCursor": None}


def test_erasing_the_user_removes_their_skill_checks(client, fill_bank, user_id, skill):
    fill_bank(skill)
    new_goal(client, user_id, "check-goal")
    check = start_check(client, user_id, skill)

    assert client.delete(f"/users/{user_id}").status_code == 204

    assert history(client, user_id) == {"items": [], "nextCursor": None}
    assert_problem(client.get(checks_url(user_id, check["id"])), 404, "not-found")
