"""The operator's Question Bank endpoints as a contract: shapes, pagination and each refusal.

The bank is shared by every test of an xdist worker: each test banks questions for a skill of
its own and narrows what it reads to that skill.
"""

import pytest

from tests.api.helpers import assert_problem
from tests.question_bank import check_graph_data

QUESTIONS = "/question-bank/questions"
STORED_AT = "2026-12-01T09:30:00Z"
EMPTY_PAGE = {"items": [], "nextCursor": None}


@pytest.fixture
def skill() -> int:
    """A skill id no other test banks questions for."""
    return check_graph_data()["nodes"][0]["id"]


def listed(client, **params) -> dict:
    response = client.get(QUESTIONS, params=params)
    assert response.status_code == 200
    return response.json()


def ids(items) -> list[str]:
    return [str(item["id"] if isinstance(item, dict) else item.id) for item in items]


def test_questions_are_listed_with_their_keys_and_rubrics_v4(client, fill_bank, skill):
    multiple_choice, explain_back = fill_bank(skill, 2, mc=1, eb=1)

    page = listed(client, skill=skill)

    assert page["nextCursor"] is None
    by_kind = {item["kind"]: item for item in page["items"]}
    assert len(page["items"]) == 2
    assert by_kind["mc"] == {
        "id": str(multiple_choice.id),
        "skill": skill,
        "level": 2,
        "kind": "mc",
        "prompt": "MC question 1",
        "createdAt": STORED_AT,
        "options": [
            {"text": "Option 0", "correct": True, "misconception": None},
            {"text": "Option 1", "correct": False, "misconception": "Misconception 1"},
            {"text": "Option 2", "correct": False, "misconception": "Misconception 2"},
            {"text": "Option 3", "correct": False, "misconception": "Misconception 3"},
        ],
    }
    assert by_kind["eb"] == {
        "id": str(explain_back.id),
        "skill": skill,
        "level": 2,
        "kind": "eb",
        "prompt": "EB question 1",
        "createdAt": STORED_AT,
        "criteria": [
            {"id": "K1", "text": "Criterion 1", "points": 2},
            {"id": "K2", "text": "Criterion 2", "points": 1},
            {"id": "K3", "text": "Criterion 3", "points": 1},
        ],
    }


def test_the_questions_are_paged(client, fill_bank, skill):
    # Stored at the same time, so the newest-first order falls back on the id.
    in_order = sorted(ids(fill_bank(skill, mc=2, eb=1)), reverse=True)

    first_page = listed(client, skill=skill, limit=2)
    second_page = listed(client, skill=skill, limit=2, cursor=first_page["nextCursor"])

    assert ids(first_page["items"]) == in_order[:2]
    assert ids(second_page["items"]) == in_order[2:]
    assert second_page["nextCursor"] is None
    assert listed(client, skill=skill)["items"] == first_page["items"] + second_page["items"]


def test_the_questions_can_be_narrowed_to_a_skill_a_level_and_a_kind(client, fill_bank, skill):
    mc_1, eb_1 = fill_bank(skill, 1, mc=1, eb=1)
    (mc_2,) = fill_bank(skill, 2, mc=1, eb=0)

    assert sorted(ids(listed(client, skill=skill)["items"])) == sorted(ids([mc_1, eb_1, mc_2]))
    assert ids(listed(client, skill=skill, level=2)["items"]) == ids([mc_2])
    assert ids(listed(client, skill=skill, kind="eb")["items"]) == ids([eb_1])
    assert listed(client, skill=skill, level=2, kind="eb") == EMPTY_PAGE


def test_a_skill_that_isnt_in_the_graph_gives_an_empty_page(client, skill):
    assert listed(client, skill=skill) == EMPTY_PAGE
    assert listed(client, skill=skill, limit=100) == EMPTY_PAGE
    # The largest and the smallest id the column holds.
    assert listed(client, skill=2**31 - 1) == EMPTY_PAGE
    assert listed(client, skill=-(2**31)) == EMPTY_PAGE


@pytest.mark.parametrize(
    ("parameter", "value"),
    [
        ("level", 0),
        ("level", 5),
        ("kind", "essay"),
        ("skill", "sql"),
        # More than the skill id column holds: it can't match, and it must not reach the query.
        ("skill", 2**31),
        ("skill", -(2**31) - 1),
        ("limit", 0),
        ("limit", 101),
    ],
)
def test_an_invalid_parameter_is_rejected(client, parameter, value):
    response = client.get(QUESTIONS, params={parameter: value})

    body = assert_problem(response, 422, "validation-failed")
    assert [error["parameter"] for error in body["errors"]] == [parameter]


def test_a_malformed_cursor_is_rejected(client):
    response = client.get(QUESTIONS, params={"cursor": "not-a-cursor"})

    assert_problem(response, 400, "invalid-cursor")


def test_a_cursor_only_works_with_the_filters_it_was_issued_for(client, fill_bank, skill):
    fill_bank(skill, mc=2, eb=0)
    cursor = listed(client, skill=skill, limit=1)["nextCursor"]

    same_filters = listed(client, skill=skill, limit=1, cursor=cursor)
    other_filters = client.get(QUESTIONS, params={"skill": skill, "kind": "mc", "cursor": cursor})

    assert len(same_filters["items"]) == 1
    assert_problem(other_filters, 400, "invalid-cursor")


def test_the_counts_say_how_many_questions_each_increment_has_of_each_kind_v4(
    client, fill_bank, skill
):
    fill_bank(skill, 2, mc=1, eb=0)
    fill_bank(skill, 1, mc=2, eb=3)
    fill_bank(skill, 3, mc=0, eb=1)

    response = client.get("/question-bank/counts")

    assert response.status_code == 200
    # Other tests' skills are counted too: the whole list is `count_questions`'s test.
    assert [row for row in response.json() if row["skill"] == skill] == [
        {"skill": skill, "level": 1, "mc": 2, "eb": 3},
        {"skill": skill, "level": 2, "mc": 1, "eb": 0},
        {"skill": skill, "level": 3, "mc": 0, "eb": 1},
    ]


def test_the_question_bank_takes_no_writes(client):
    response = client.post(QUESTIONS, json={"skill": 1, "level": 1})

    assert_problem(response, 405, "method-not-allowed")
