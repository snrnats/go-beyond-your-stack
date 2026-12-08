import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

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


def test_a_topic_done_under_an_archived_goal_starts_done_c12(client, user_id):
    old = new_goal(client, user_id)
    ts_why = next(s for s in old["steps"] if s["topic"])
    change_step(client, user_id, ts_why, "complete", json={"note": "Read it"})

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


# Progress (§5): complete, skip, reopen and next.


def step_url(user_id: str, step: dict, action: str, goal_id="current") -> str:
    return goals_url(user_id, goal_id, "steps", step["id"], action)


def change_step(client, user_id, step: dict, action: str, **kwargs) -> dict:
    response = client.post(step_url(user_id, step, action), **kwargs)
    assert response.status_code == 200
    return response.json()


def find_step(goal: dict, skill: int, level: int, topic: str | None = None) -> dict:
    return next(
        s
        for s in goal["steps"]
        if (s["skill"], s["level"], s["topic"] and s["topic"]["id"]) == (skill, level, topic)
    )


def todo(goal: dict) -> list[dict]:
    return [s for s in goal["steps"] if s["state"] == "todo"]


def test_complete_skip_and_reopen_return_the_goal_c1_c3(settings, graph_data, user_id):
    graph_data["topics"] += [
        {"id": f"ts-{n}", "skill": 2, "level": 1, "order": 2 + n, "title": "TS", "minutes": 15}
        for n in (1, 2, 3)
    ]
    settings.skill_graph_path.write_text(json.dumps(graph_data), encoding="utf-8")
    with start(settings) as client:
        goal = new_goal(client, user_id)
        ts_why, ts_types = find_step(goal, 2, 1, "ts-why"), find_step(goal, 2, 1, "ts-types")

        completed = change_step(client, user_id, ts_why, "complete", json={"note": "Read it"})
        skipped = change_step(client, user_id, ts_types, "skip")
        reopened = change_step(client, user_id, ts_why, "reopen")

    assert find_step(completed, 2, 1, "ts-why") == {
        **ts_why,
        "state": "done",
        "completion": {"source": "user", "at": "2026-12-08T10:00:00Z", "note": "Read it"},
    }
    assert find_step(skipped, 2, 1, "ts-types")["state"] == "skipped"
    assert find_step(reopened, 2, 1, "ts-why") == ts_why
    assert reopened["revision"] == goal["revision"]


def test_completing_without_a_body_records_no_note(client, user_id):
    goal = new_goal(client, user_id)

    completed = change_step(client, user_id, goal["steps"][0], "complete")

    assert completed["steps"][0]["completion"]["note"] is None


def test_finishing_typescript_3_raises_the_profile_and_next_moves_on_ac1(example_client, user_id):
    # JavaScript (7) 3: TypeScript (26) is assumed at 2, so only its 2 -> 3 increment is left.
    client = example_client
    set_skills(client, user_id, (7, 3))
    goal = new_goal(client, user_id, "backend-nodejs-engineer")
    typescript = [s for s in goal["steps"] if s["skill"] == 26]
    assert [s["level"] for s in typescript] == [3, 3, 3, 3]

    for step in typescript:
        goal = change_step(client, user_id, step, "complete")

    assert {"skill": 26, "level": 3, "years": 0, "source": "path"} in client.get(
        f"/users/{user_id}/skills"
    ).json()
    assert 26 not in item_skills(goal)
    next_steps = client.get(goals_url(user_id, "current", "next")).json()["steps"]
    assert next_steps == todo(goal)[:1]
    assert next_steps[0]["skill"] != 26


def test_skips_are_limited_per_increment_ac2(settings, graph_data, user_id):
    # TypeScript 1 gets 5 Topics, and Node.js 1 gets 3.
    graph_data["topics"] += [
        {"id": f"ts-{n}", "skill": 2, "level": 1, "order": 2 + n, "title": "TS", "minutes": 15}
        for n in (1, 2, 3)
    ] + [
        {"id": f"node-{n}", "skill": 3, "level": 1, "order": n, "title": "Node", "minutes": 15}
        for n in (1, 2, 3)
    ]
    settings.skill_graph_path.write_text(json.dumps(graph_data), encoding="utf-8")
    with start(settings) as client:
        goal = new_goal(client, user_id)
        node, ts = find_step(goal, 3, 1, "node-1"), find_step(goal, 2, 1, "ts-1")

        refused_node = client.post(step_url(user_id, node, "skip"))
        change_step(client, user_id, ts, "skip")
        refused_ts = client.post(step_url(user_id, find_step(goal, 2, 1, "ts-2"), "skip"))

    assert_problem(refused_node, 409, "skip-limit")
    body = assert_problem(refused_ts, 409, "skip-limit")
    assert body["detail"] == "Increment (2, 1) allows 1 skipped step(s)"


def test_next_fits_the_time_budget_c7(client, user_id):
    new_goal(client, user_id)
    # Without JavaScript the path is Node.js 1 (placeholder), ts-why (15), ts-types (20), then
    # Node.js 2 (placeholder).
    goal = client.put(
        goals_url(user_id, "current", "adjustments", 1), json={"kind": "exclusion"}
    ).json()

    def next_steps(minutes: int) -> tuple[list[str | None], bool]:
        response = client.get(goals_url(user_id, "current", "next"), params={"minutes": minutes})
        body = response.json()
        return [s["topic"] and s["topic"]["id"] for s in body["steps"]], body["overBudget"]

    assert next_steps(600) == ([None], True)
    change_step(client, user_id, todo(goal)[0], "complete")
    assert next_steps(14) == (["ts-why"], True)
    assert next_steps(15) == (["ts-why"], False)
    assert next_steps(35) == (["ts-why", "ts-types"], False)
    assert next_steps(600) == (["ts-why", "ts-types"], False)  # the placeholder ends the run


def test_next_within_20_minutes_ac3(example_client, user_id):
    set_skills(example_client, user_id, (7, 3))
    goal = new_goal(example_client, user_id, "backend-nodejs-engineer")

    response = example_client.get(goals_url(user_id, "current", "next?minutes=20"))

    # The path starts with nodejs-1-runtime-overview (15), then nodejs-1-modules-npm (20).
    assert response.status_code == 200
    body = response.json()
    assert [(s["topic"]["id"], s["minutes"]) for s in todo(goal)[:2]] == [
        ("nodejs-1-runtime-overview", 15),
        ("nodejs-1-modules-npm", 20),
    ]
    assert (body["steps"], body["overBudget"]) == (todo(goal)[:1], False)


def test_a_returning_user_sees_the_days_since_their_last_activity_ac4(client, user_id):
    goal = new_goal(client, user_id)
    change_step(client, user_id, find_step(goal, 3, 1), "complete")
    client.app.dependency_overrides[utc_now] = lambda: NOW + timedelta(hours=1)
    goal = change_step(client, user_id, find_step(goal, 1, 1), "complete")
    client.app.dependency_overrides[utc_now] = lambda: NOW + timedelta(days=3, hours=1)

    response = client.get(goals_url(user_id, "current", "next"))

    assert response.status_code == 200
    assert response.json() == {
        "steps": todo(goal)[:1],
        "overBudget": False,
        "lastCompleted": goal["steps"][0],
        "daysSinceLastActivity": 3,
    }
    assert client.get(goals_url(user_id, "current")).json() == goal


def test_next_without_activity_has_no_last_completed_step(client, user_id):
    goal = new_goal(client, user_id)

    body = client.get(goals_url(user_id, goal["id"], "next")).json()

    assert (body["lastCompleted"], body["daysSinceLastActivity"]) == (None, None)


# Progress refusals: each documented error once.


def test_an_unknown_step_is_not_found(client, user_id):
    new_goal(client, user_id)

    response = client.post(step_url(user_id, {"id": uuid4()}, "complete"))

    assert_problem(response, 404, "not-found")


def test_next_without_an_active_goal_is_refused(client, user_id):
    assert_problem(client.get(goals_url(user_id, "current", "next")), 404, "no-active-goal")


def test_an_obsolete_step_cant_be_completed_c6(client, user_id):
    goal = new_goal(client, user_id)
    client.put(goals_url(user_id, "current", "adjustments", 3), json={"kind": "exclusion"})

    response = client.post(step_url(user_id, find_step(goal, 3, 1), "complete"))

    assert_problem(response, 409, "step-obsolete")


def test_a_step_change_its_state_doesnt_allow_is_refused(client, user_id):
    goal = new_goal(client, user_id)

    response = client.post(step_url(user_id, goal["steps"][0], "reopen"))

    assert_problem(response, 409, "invalid-step-transition")
    assert client.get(goals_url(user_id, "current")).json() == goal


def test_step_changes_on_an_archived_goal_are_refused(client, user_id):
    old = new_goal(client, user_id)
    new_goal(client, user_id)

    response = client.post(step_url(user_id, old["steps"][0], "complete", goal_id=old["id"]))

    assert_problem(response, 409, "goal-archived")


@pytest.mark.parametrize(
    ("request_line", "body", "error"),
    [
        pytest.param(
            "POST steps/{step}/complete", {"note": "x" * 501}, {"pointer": "/note"}, id="note"
        ),
        pytest.param("GET next?minutes=0", None, {"parameter": "minutes"}, id="minutes 0"),
        pytest.param("GET next?minutes=ten", None, {"parameter": "minutes"}, id="not a number"),
        pytest.param("POST steps/not-a-step/skip", None, {"parameter": "stepId"}, id="step id"),
    ],
)
def test_invalid_progress_requests_are_rejected(client, user_id, request_line, body, error):
    goal = new_goal(client, user_id)
    method, path = request_line.split()
    url = goals_url(user_id, "current", path.format(step=goal["steps"][0]["id"]))

    response = client.request(method, url, json=body)

    errors = assert_problem(response, 422, "validation-failed")["errors"]
    assert [{k: e[k] for k in error} for e in errors] == [error]
    assert client.get(goals_url(user_id, "current")).json() == goal
