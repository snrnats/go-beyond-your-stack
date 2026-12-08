import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from go_beyond_your_stack.clock import utc_now
from go_beyond_your_stack.main import create_app
from go_beyond_your_stack.settings import Settings

PROBLEMS = "https://go-beyond-your-stack.internal/problems/"
NOW = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)

# The tiny graph (tests/conftest.py) plus Express (4), which needs HTTP (5) at level 1. Both 2
# (TypeScript) and 3 (Node.js) need 1 (JavaScript) at level 2; 1 -> 2 is a strong transfer.


@pytest.fixture
def graph_data(graph_data):
    graph_data["nodes"] += [{"id": 4, "name": "Express"}, {"id": 5, "name": "HTTP"}]
    graph_data["prerequisites"].append({"skill": 4, "requires": 5, "minLevel": 1})
    return graph_data


def start(settings: Settings) -> TestClient:
    app = create_app(settings)
    app.dependency_overrides[utc_now] = lambda: NOW
    return TestClient(app)


@pytest.fixture
def client(settings):
    with start(settings) as client:
        yield client


@pytest.fixture
def example_client(database_url):
    """On the real example graph, for the acceptance tests that name real skills."""
    settings = Settings(database_url=database_url, recalculate_outdated_goals_on_startup=False)
    with start(settings) as client:
        yield client


def goals_url(user_id: str, *path: object) -> str:
    return "/".join([f"/users/{user_id}/goals", *map(str, path)])


def set_skills(client, user_id, *entries: tuple[int, int]) -> None:
    response = client.patch(
        f"/users/{user_id}/skills", json=[{"skill": s, "level": lv} for s, lv in entries]
    )
    assert response.status_code == 200


def new_goal(client, user_id, template_id="backend-node") -> dict:
    response = client.post(goals_url(user_id), json={"templateId": template_id})
    assert response.status_code == 201
    return response.json()


def item_skills(goal: dict) -> list[int]:
    return [item["skill"] for item in goal["gap"]["items"]]


def assert_problem(response, status: int, code: str) -> dict:
    assert response.status_code == status
    assert response.headers["content-type"] == "application/problem+json"
    body = response.json()
    assert body["type"] == PROBLEMS + code
    return body


def test_goal_templates_are_listed_with_their_target_profiles(client):
    response = client.get("/goal-templates")

    assert response.status_code == 200
    assert response.json() == [
        {
            "id": "backend-node",
            "kind": "role",
            "name": "Backend Node.js engineer",
            "target": [{"skill": 3, "level": 3}, {"skill": 2, "level": 2}],
        }
    ]


def test_a_new_user_has_no_goals(client, user_id):
    assert client.get(goals_url(user_id)).json() == []
    assert_problem(client.get(goals_url(user_id, "current")), 404, "no-active-goal")


def test_a_goal_has_its_gap_and_path(client, user_id):
    set_skills(client, user_id, (1, 2))

    response = client.post(goals_url(user_id), json={"templateId": "backend-node"})

    assert response.status_code == 201
    goal = response.json()
    assert response.headers["location"] == goals_url(user_id, goal["id"])
    strong = {"from": 1, "strength": "strong", "reason": "Same runtime"}
    assert goal == {
        "id": goal["id"],
        "templateId": "backend-node",
        "status": "active",
        "revision": 1,
        "graphVersion": "tiny-1",
        "gap": {
            "items": [
                {
                    "skill": 3,
                    "statedLevel": 0,
                    "assumedLevel": 0,
                    "transfer": None,
                    "effectiveLevel": 0,
                    "requiredLevel": 3,
                    "origin": "target",
                    "requiredBy": [],
                }
            ],
            "coveredSkills": [{"skill": 2, "assumedLevel": 2, "transfer": strong}],
            "adjustments": [],
        },
        "steps": [
            {
                "id": step["id"],
                "skill": 3,
                "level": level,
                "topic": None,
                "minutes": None,
                "state": "todo",
                "completion": None,
            }
            for step, level in zip(goal["steps"], [1, 2, 3], strict=True)
        ],
    }
    assert client.get(goals_url(user_id, "current")).json() == goal
    assert client.get(goals_url(user_id, goal["id"])).json() == goal


def test_a_topic_step_has_its_topic_and_minutes(client, user_id):
    goal = new_goal(client, user_id)

    ts_why = next(s for s in goal["steps"] if s["topic"])

    assert ts_why["topic"] == {
        "id": "ts-why",
        "title": "Why TypeScript",
        "summary": "What types buy you",
    }
    assert ts_why["minutes"] == 15


def test_skills_and_goal_read_back_ap1(example_client, user_id):
    # JavaScript is 7, Express.js 49 on the example graph.
    response = example_client.patch(
        f"/users/{user_id}/skills",
        json=[{"skill": 7, "level": 3, "years": 5}, {"skill": 49, "level": 2, "years": 2}],
    )
    goal = new_goal(example_client, user_id, "backend-nodejs-engineer")

    assert (
        example_client.get(f"/users/{user_id}/skills").json()
        == response.json()
        == [
            {"skill": 7, "level": 3, "years": 5, "source": "stated"},
            {"skill": 49, "level": 2, "years": 2, "source": "stated"},
        ]
    )
    assert example_client.get(goals_url(user_id, "current")).json() == goal
    assert goal["templateId"] == "backend-nodejs-engineer"
    assert example_client.get(goals_url(user_id)).json() == [
        {
            "id": goal["id"],
            "templateId": "backend-nodejs-engineer",
            "status": "active",
            "createdAt": "2026-12-08T10:00:00Z",
        }
    ]


def test_typescript_is_assumed_from_javascript_ag1_al1(example_client, user_id):
    # JavaScript (7) 3 and a target of TypeScript (26) 3: strong transfer, one increment left.
    set_skills(example_client, user_id, (7, 3))

    goal = new_goal(example_client, user_id, "backend-nodejs-engineer")

    transfer = {
        "from": 7,
        "strength": "strong",
        "reason": "Same runtime semantics; only the type system is new",
    }
    typescript = next(i for i in goal["gap"]["items"] if i["skill"] == 26)
    assert typescript == {
        "skill": 26,
        "statedLevel": 0,
        "assumedLevel": 2,
        "transfer": transfer,
        "effectiveLevel": 2,
        "requiredLevel": 3,
        "origin": "target",
        "requiredBy": [163],  # Nest.js needs TypeScript too
    }
    assert {"skill": 26, "assumedLevel": 2, "transfer": transfer} in goal["gap"]["coveredSkills"]
    assert {s["level"] for s in goal["steps"] if s["skill"] == 26} == {3}


def test_changing_the_goal_archives_the_old_one_ap2(client, user_id):
    old = new_goal(client, user_id)
    client.app.dependency_overrides[utc_now] = lambda: NOW + timedelta(minutes=1)

    new = new_goal(client, user_id)

    assert [(g["id"], g["status"]) for g in client.get(goals_url(user_id)).json()] == [
        (new["id"], "active"),
        (old["id"], "archived"),
    ]
    assert client.get(goals_url(user_id, old["id"])).json() == {**old, "status": "archived"}
    assert client.get(goals_url(user_id, "current")).json() == new


def test_an_addition_brings_its_prerequisites_ag2(client, user_id):
    new_goal(client, user_id)

    response = client.put(
        goals_url(user_id, "current", "adjustments", 4), json={"kind": "addition", "level": 2}
    )

    assert response.status_code == 200
    items = {i["skill"]: i for i in response.json()["gap"]["items"]}
    assert (items[4]["origin"], items[4]["requiredLevel"]) == ("addition", 2)
    assert (items[5]["origin"], items[5]["requiredBy"]) == ("prerequisite", [4])
    assert response.json()["gap"]["adjustments"] == [{"skill": 4, "kind": "addition", "level": 2}]


def test_an_exclusion_stays_after_an_unrelated_skill_change_ag3_ac5(client, user_id):
    goal = new_goal(client, user_id)

    response = client.put(
        goals_url(user_id, goal["id"], "adjustments", 3), json={"kind": "exclusion"}
    )

    assert response.status_code == 200
    excluded = response.json()
    assert excluded["revision"] == 2
    assert 3 not in item_skills(excluded)
    assert {s["state"] for s in excluded["steps"] if s["skill"] == 3} == {"obsolete"}
    set_skills(client, user_id, (5, 1))
    current = client.get(goals_url(user_id, "current")).json()
    assert current["revision"] == 3
    assert 3 not in item_skills(current)
    assert current["gap"]["adjustments"] == [{"skill": 3, "kind": "exclusion", "level": None}]


def test_i_already_know_it_changes_the_profile_not_the_adjustments_ag4(client, user_id):
    goal = new_goal(client, user_id)
    assert 2 in item_skills(goal)

    set_skills(client, user_id, (2, 2))

    current = client.get(goals_url(user_id, "current")).json()
    assert 2 not in item_skills(current)
    assert current["gap"]["adjustments"] == []


def test_deleting_an_adjustment_restores_the_item(client, user_id):
    new_goal(client, user_id)
    client.put(goals_url(user_id, "current", "adjustments", 3), json={"kind": "exclusion"})

    response = client.delete(goals_url(user_id, "current", "adjustments", 3))

    assert response.status_code == 200
    assert response.json()["gap"]["adjustments"] == []
    assert 3 in item_skills(response.json())


def test_a_topic_done_under_an_archived_goal_starts_done_c12(client, user_id, database_url):
    old = new_goal(client, user_id)
    ts_why = next(s for s in old["steps"] if s["topic"])
    # Slice 4 completes steps over HTTP; until then, mark the step done in the database.
    engine = create_engine(database_url, poolclass=NullPool)
    with engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE steps SET state = 'done', completion_source = 'user',"
                " completed_at = :at, completion_note = 'Read it' WHERE id = :id"
            ),
            {"at": NOW, "id": ts_why["id"]},
        )
    engine.dispose()

    new = new_goal(client, user_id)

    copied = next(s for s in new["steps"] if s["topic"] and s["topic"]["id"] == "ts-why")
    assert copied["id"] != ts_why["id"]
    assert copied["state"] == "done"
    assert copied["completion"] == {
        "source": "user",
        "at": "2026-12-08T10:00:00Z",
        "note": "Read it",
    }


def test_a_new_graph_version_recalculates_the_active_goal_on_startup_c9(
    settings, graph_data, private_database_url, user_id
):
    settings = settings.model_copy(
        update={"database_url": private_database_url, "recalculate_outdated_goals_on_startup": True}
    )
    with start(settings) as client:
        new_goal(client, user_id)
    graph_data["version"] = "tiny-2"
    settings.skill_graph_path.write_text(json.dumps(graph_data), encoding="utf-8")

    with start(settings) as client:
        goal = client.get(goals_url(user_id, "current")).json()

    assert (goal["graphVersion"], goal["revision"]) == ("tiny-2", 2)


# Refusals: each documented error once.


def test_an_unknown_goal_is_not_found(client, user_id):
    new_goal(client, user_id)

    body = assert_problem(client.get(goals_url(user_id, uuid4())), 404, "not-found")

    assert body["instance"].startswith(goals_url(user_id))


def test_another_users_goal_is_not_found(client, user_id):
    goal = new_goal(client, user_id)

    assert_problem(client.get(goals_url("someone-else", goal["id"])), 404, "not-found")


def test_a_malformed_goal_id_is_rejected(client, user_id):
    body = assert_problem(client.get(goals_url(user_id, "latest")), 422, "validation-failed")

    assert body["errors"] == [
        {"detail": "Must be a goal id (a UUID) or 'current'", "parameter": "goalId"}
    ]


@pytest.mark.parametrize(
    ("body", "detail"),
    [
        ({"templateId": "astronaut"}, "Unknown goal template id 'astronaut'"),
        ({}, "Field required"),
    ],
)
def test_an_invalid_template_is_rejected_and_nothing_is_saved(client, user_id, body, detail):
    response = client.post(goals_url(user_id), json=body)

    problem = assert_problem(response, 422, "validation-failed")
    assert problem["errors"] == [{"detail": detail, "pointer": "/templateId"}]
    assert client.get(goals_url(user_id)).json() == []


def test_writes_to_an_archived_goal_are_refused(client, user_id):
    old = new_goal(client, user_id)
    new_goal(client, user_id)

    url = goals_url(user_id, old["id"], "adjustments", 3)
    assert_problem(client.put(url, json={"kind": "exclusion"}), 409, "goal-archived")
    assert_problem(client.delete(url), 409, "goal-archived")
    assert client.get(goals_url(user_id, old["id"])).json() == {**old, "status": "archived"}


def test_an_adjustment_without_an_active_goal_is_refused(client, user_id):
    response = client.put(
        goals_url(user_id, "current", "adjustments", 3), json={"kind": "exclusion"}
    )

    assert_problem(response, 404, "no-active-goal")


@pytest.mark.parametrize(
    ("skill", "body", "error"),
    [
        (99, {"kind": "exclusion"}, {"detail": "Unknown skill id 99", "parameter": "skillId"}),
        (3, {"kind": "addition"}, {"detail": "An addition needs a level", "pointer": "/level"}),
        (
            3,
            {"kind": "exclusion", "level": 1},
            {"detail": "An exclusion takes no level", "pointer": "/level"},
        ),
    ],
)
def test_an_invalid_adjustment_is_rejected(client, user_id, skill, body, error):
    goal = new_goal(client, user_id)

    response = client.put(goals_url(user_id, "current", "adjustments", skill), json=body)

    assert assert_problem(response, 422, "validation-failed")["errors"] == [error]
    assert client.get(goals_url(user_id, "current")).json() == goal


@pytest.mark.parametrize(
    ("body", "pointer"),
    [({"kind": "removal"}, "/kind"), ({"kind": "addition", "level": 5}, "/level")],
)
def test_an_unreadable_adjustment_is_rejected(client, user_id, body, pointer):
    new_goal(client, user_id)

    response = client.put(goals_url(user_id, "current", "adjustments", 3), json=body)

    errors = assert_problem(response, 422, "validation-failed")["errors"]
    assert [e["pointer"] for e in errors] == [pointer]


def test_deleting_a_missing_adjustment_is_not_found(client, user_id):
    new_goal(client, user_id)

    response = client.delete(goals_url(user_id, "current", "adjustments", 3))

    assert_problem(response, 404, "not-found")
